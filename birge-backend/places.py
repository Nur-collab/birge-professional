"""Single source of truth for Bishkek/Chuy places.

Every place has stable ``id``, display ``name``, coordinates and aliases.
``aliases`` are the strings users type: Russian/Kyrgyz variants, old names,
"жилмассив"/"ж/м"/"мкр" prefixes, etc.  A normalized alias must be unique
across the catalog -- the import fails otherwise, so two places can never
silently compete for the same query.

This module is the only place where hub/landmark data lives.  The API
(``routers/places.py``), geocoder (``geo.py``) and both frontend lists read
from here instead of keeping their own copies.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# Categories drive UI grouping; only HUB_CATEGORIES are shown in the
# "popular places" disclosure on the dashboard.
CATEGORIES: frozenset[str] = frozenset(
    {"center", "districts", "markets", "chuy", "education", "health", "parks"}
)
HUB_CATEGORIES: frozenset[str] = frozenset({"center", "districts", "markets", "education"})

# Kyrgyzstan / Chuy valley viewport used by the geocoder; keep catalog points inside it.
KG_BBOX: tuple[float, float, float, float] = (39.0, 43.5, 69.0, 80.5)


@dataclass(frozen=True, slots=True)
class Place:
    id: str
    name: str
    category: str
    lat: float
    lng: float
    aliases: tuple[str, ...] = ()
    show_in_hubs: bool = False
    city: str = "Бишкек"


def _p(
    place_id: str,
    name: str,
    category: str,
    lat: float,
    lng: float,
    aliases: tuple[str, ...] = (),
    *,
    hubs: bool = False,
    city: str = "Бишкек",
) -> Place:
    return Place(place_id, name, category, lat, lng, aliases, hubs, city)


# fmt: off
PLACES: tuple[Place, ...] = (
    # --- Bishkek centre & landmarks ---
    _p("tsum", "ЦУМ (Центр)", "center", 42.8757, 74.6131,
       ("цум", "цум азия", "центральный универмаг"), hubs=True),
    _p("ala_too", "Площадь Ала-Тоо", "center", 42.8761, 74.6037,
       ("площадь ала тоо", "ала тоо", "площадь")),
    _p("asia_mall", "ТРК Asia Mall", "center", 42.8557, 74.5850,
       ("asia mall", "азия молл", "трк азия молл"), hubs=True),
    _p("yuzhnaya", "Южная Магистраль", "center", 42.8289, 74.5953,
       ("южная магистраль", "южные магистрали", "магистраль"), hubs=True),
    _p("polytech", "Политех (КГТУ)", "education", 42.8439, 74.5877,
       ("политех", "кгуста", "кгту", "политехнический университет", "кгту им раззакова"), hubs=True),
    _p("bgu", "БГУ им. Карасаева", "education", 42.8453, 74.6020,
       ("бгу", "бгу им карасаева", "бишкекский гуманитарный университет"), hubs=True),
    _p("gum", "ГУМ «Чынар»", "center", 42.8748, 74.6152,
       ("гум", "гум чынар", "чынар"), hubs=True),
    _p("dordoy_plaza", "ТРЦ «Дордой Плаза»", "center", 42.8746, 74.6184,
       ("дордой плаза", "трц дордой плаза", "плаза"), hubs=True),
    _p("technopark", "Технопарк", "center", 42.8548, 74.6245,
       ("технопарк", "technopark")),
    _p("ala_archa_mall", "ТРЦ «Ала-Арча»", "center", 42.8285, 74.5815,
       ("трц ала арча", "ала арча молл", "ala archa mall")),
    _p("vefa", "ВЕФА Центр", "center", 42.8575, 74.6095, ("вефа", "vefa", "вефа центр"), hubs=True),
    _p("bishkek_park", "Бишкек Парк", "center", 42.8750, 74.5905,
       ("бишкек парк", "bishkek park", "тц бишкек парк"), hubs=True),
    _p("filarmoniya", "Филармония", "center", 42.8788, 74.5875, ("филармония",)),
    _p("zhd_vokzal", "Ж/Д Вокзал (Бишкек-2)", "center", 42.8645, 74.6048,
       ("ж д вокзал", "жд вокзал", "вокзал", "бишкек 2")),
    _p("zapadny", "Западный автовокзал", "center", 42.8855, 74.5485,
       ("западный автовокзал", "западный")),
    _p("vostochny", "Восточный автовокзал", "center", 42.8867, 74.6279,
       ("восточный автовокзал",)),
    _p("center", "Центр (Бишкек)", "center", 42.8772, 74.6062,
       ("центр", "бишкек", "центр города")),

    # --- Residential districts & novostroiki ---
    _p("asanbay", "мкр. Асанбай", "districts", 42.8240, 74.6305,
       ("асанбай", "жилмассив асанбай", "микрорайон асанбай"), hubs=True),
    _p("dzhal", "мкр. Джал", "districts", 42.8425, 74.5620,
       ("джал", "жилмассив джал", "нижний джал", "верхний джал"), hubs=True),
    _p("tunguch", "мкр. Тунгуч", "districts", 42.8534, 74.6883,
       ("тунгуч", "жилмассив тунгуч"), hubs=True),
    _p("vostok5", "мкр. Восток-5", "districts", 42.8752, 74.6378,
       ("восток 5", "восток-5", "жилмассив восток 5"), hubs=True),
    _p("mkr3", "мкр. 3", "districts", 42.8380, 74.6225,
       ("мкр 3", "3 микрорайон", "3 мкр")),
    _p("mkr4", "мкр. 4", "districts", 42.8362, 74.6262,
       ("мкр 4", "4 микрорайон", "4 мкр")),
    _p("mkr5", "мкр. 5", "districts", 42.8355, 74.6210,
       ("мкр 5", "5 микрорайон", "5 мкр")),
    _p("mkr6", "мкр. 6", "districts", 42.8328, 74.6258,
       ("мкр 6", "6 микрорайон", "6 мкр")),
    _p("mkr7", "мкр. 7", "districts", 42.8315, 74.6160,
       ("мкр 7", "7 микрорайон", "7 мкр", "жилмассив мкр 7"), hubs=True),
    _p("mkr8", "мкр. 8", "districts", 42.8287, 74.6215,
       ("мкр 8", "8 микрорайон", "8 мкр")),
    _p("mkr9", "мкр. 9", "districts", 42.8300, 74.6115,
       ("мкр 9", "9 микрорайон", "9 мкр")),
    _p("mkr10", "мкр. 10", "districts", 42.8268, 74.6140,
       ("мкр 10", "10 микрорайон", "10 мкр")),
    _p("mkr11", "мкр. 11", "districts", 42.8212, 74.6290,
       ("мкр 11", "11 микрорайон", "11 мкр")),
    _p("mkr12", "мкр. 12", "districts", 42.8140, 74.6365,
       ("мкр 12", "12 микрорайон", "12 мкр"), hubs=True),
    _p("kok_zhar", "Кок-Жар", "districts", 42.8458, 74.6394,
       ("кок жар", "көк жар", "жилмассив кок жар"), hubs=True),
    _p("ala_archa", "ЖК «Ала-Арча»", "districts", 42.8380, 74.5520,
       ("ала арча", "жилмассив ала арча", "жк ала арча"), hubs=True),
    _p("archa_beshik", "ж/м Арча-Бешик", "districts", 42.8195, 74.5445,
       ("арча бешик", "жилмассив арча бешик", "жм арча бешик"), hubs=True),
    _p("ak_ordo", "ж/м Ак-Ордо", "districts", 42.8360, 74.5045,
       ("ак ордо", "жилмассив ак ордо", "жм ак ордо"), hubs=True),
    _p("ak_orgo", "ж/м Ак-Өргө", "districts", 42.8476, 74.5219,
       ("ак орго", "ак өргө", "жилмассив ак орго"), hubs=True),
    _p("ak_bosogo", "ж/м Ак-Босого", "districts", 42.9219, 74.5890,
       ("ак босого", "жилмассив ак босого")),
    _p("novopavlovka", "Новопавловка", "districts", 42.8712, 74.5025,
       ("новопавловка", "с новопавловка")),
    _p("kyzyl_asker", "Кызыл-Аскер", "districts", 42.8768, 74.5415,
       ("кызыл аскер", "кызыласкер")),
    _p("lebedinovka", "Лебединовка", "districts", 42.8855, 74.6775,
       ("лебединовка", "с лебединовка")),
    _p("rabochiy_gorodok", "Рабочий городок", "districts", 42.8602, 74.5585,
       ("рабочий городок", "раб городок")),
    _p("pishpek", "Пишпек", "districts", 42.8648, 74.5425,
       ("пишпек", "жм пишпек")),
    _p("orok", "Орок", "districts", 42.8185, 74.5130,
       ("орок", "жм орок", "с орок")),
    _p("ruhiy_muras", "ж/м Рухий-Мурас", "districts", 42.8615, 74.7160,
       ("рухий мурас", "жилмассив рухий мурас")),
    _p("altyn_ordo", "ж/м Алтын-Ордо", "districts", 42.8475, 74.6960,
       ("алтын ордо", "жилмассив алтын ордо")),
    _p("ene_say", "ж/м Эне-Сай", "districts", 42.9278, 74.6365,
       ("эне сай", "жилмассив эне сай")),
    _p("alamedin1", "Жилмассив Аламедин-1", "districts", 42.8780, 74.6847,
       ("аламедин 1", "жилмассив аламедин 1", "аламедин-1")),
    _p("kara_zhigach", "Жилмассив Кара-Жыгач", "districts", 42.8612, 74.6570,
       ("кара жыгач", "жилмассив кара жыгач")),

    # --- Markets ---
    _p("dordoy", "Рынок Дордой", "markets", 42.9386, 74.6205,
       ("дордой", "рынок дордой", "дордой базар"), hubs=True),
    _p("osh_bazar", "Ошский базар", "markets", 42.8758, 74.5705,
       ("ошский базар", "ош базар", "ошский рынок"), hubs=True),
    _p("alamedin_bazar", "Аламединский базар", "markets", 42.8866, 74.6378,
       ("аламединский базар", "аламединский рынок"), hubs=True),
    _p("kudaibergen", "Кудайберген", "markets", 42.8814, 74.5230,
       ("кудайберген", "рынок кудайберген"), hubs=True),
    _p("orto_say", "Орто-Сайский рынок", "markets", 42.8390, 74.6145,
       ("орто сай", "орто сайский рынок"), hubs=True),
    _p("madina", "Рынок «Мадина»", "markets", 42.8780, 74.6512,
       ("мадина", "рынок мадина", "мадина базар"), hubs=True),
    _p("taatan", "ТЦ «Таатан»", "markets", 42.8742, 74.6455,
       ("таатан", "тц таатан")),
    _p("bereket", "ТК «Берекет»", "markets", 42.8732, 74.5735,
       ("берекет", "тк берекет")),

    # --- Education, healthcare, parks ---
    _p("auca", "АУЦА", "education", 42.8117, 74.6271,
       ("ауца", "американский университет в центральной азии"), hubs=True),
    _p("knu", "КНУ им. Баласагына", "education", 42.8824, 74.5871,
       ("кну", "кну им баласагына", "кыргызский национальный университет", "баласагына"), hubs=True),
    _p("krsu", "Кыргызско-Российский университет", "education", 42.8747, 74.6282,
       ("крсу", "кыргызско российский университет", "славянский", "славянский университет"), hubs=True),
    _p("ktu_manas", "КТУ «Манас»", "education", 42.8342, 74.5762,
       ("кту манас", "университет манас", "манас университет"), hubs=True),
    _p("kgma", "КГМА (Медакадемия)", "education", 42.8465, 74.6075,
       ("кгма", "медакадемия", "медицинская академия"), hubs=True),
    _p("ala_too_uni", "МУ «Ала-Тоо»", "education", 42.8562, 74.6820,
       ("му ала тоо", "университет ала тоо", "ала тоо университет"), hubs=True),
    _p("knau", "КНАУ им. Скрябина", "education", 42.8452, 74.6115,
       ("кнау", "сельхозуниверситет", "аграрный университет")),
    _p("gkb1", "ГКБ №1 (Скорая)", "health", 42.8837, 74.5559,
       ("гкб 1", "гкб №1", "городская клиническая больница 1", "больница 1")),
    _p("national_hospital", "Национальный госпиталь", "health", 42.8713, 74.5973,
       ("национальный госпиталь", "госпиталь")),
    _p("panfilov_park", "Парк Панфилова", "parks", 42.8792, 74.5998,
       ("парк панфилова", "панфилова")),
    _p("park_pobedy", "Парк Победы", "parks", 42.8260, 74.6060,
       ("парк победы", "южные ворота")),

    # --- Chuy valley (searchable, not top intra-city hubs) ---
    _p("manas", "Аэропорт Манас", "chuy", 43.0613, 74.4776,
       ("аэропорт манас", "манас", "аэропорт"), city="Чуйская область"),
    _p("kant", "г. Кант", "chuy", 42.8910, 74.8505,
       ("кант", "г кант"), city="Чуйская область"),
    _p("tokmok", "г. Токмок", "chuy", 42.8419, 75.3015,
       ("токмок", "г токмок"), city="Чуйская область"),
    _p("sokuluk", "с. Сокулук", "chuy", 42.8569, 74.2940,
       ("сокулук", "с сокулук"), city="Чуйская область"),
    _p("kara_balta", "г. Кара-Балта", "chuy", 42.8140, 73.8481,
       ("кара балта", "г кара балта"), city="Чуйская область"),
)
# fmt: on


def normalize_place(value: str) -> str:
    """Lowercase, unify Kyrgyz letters and turn punctuation into spaces."""
    text = (
        (value or "")
        .lower()
        .replace("ё", "е")
        .replace("ө", "о")
        .replace("ү", "у")
        .replace("ң", "н")
    )
    text = re.sub(r"[^0-9a-zа-я]+", " ", text)
    return " ".join(text.split())


def _build_alias_index() -> dict[str, Place]:
    index: dict[str, Place] = {}
    for place in PLACES:
        for raw in (place.name, *place.aliases):
            key = normalize_place(raw)
            if not key:
                continue
            existing = index.get(key)
            if existing is not None and existing.id != place.id:
                raise ValueError(
                    f"Duplicate place alias {key!r}: {existing.id!r} and {place.id!r}"
                )
            index[key] = place
    return index


ALIAS_INDEX: dict[str, Place] = _build_alias_index()
# Longest aliases first so "Аламедин-1" wins over the shorter "Аламедин" prefix.
_ALIASES_BY_LENGTH: tuple[str, ...] = tuple(
    sorted(ALIAS_INDEX, key=lambda alias: (-len(alias), alias))
)


def find_place(query: str) -> Place | None:
    """Resolve a free-form place string to a catalog entry.

    Exact alias match wins; otherwise the longest alias that appears as a
    whole phrase inside the query is used.  Short aliases (<3 chars) never
    match by substring, so "7" cannot capture an unrelated address.
    """
    normalized = normalize_place(query)
    if not normalized:
        return None
    exact = ALIAS_INDEX.get(normalized)
    if exact is not None:
        return exact
    padded = f" {normalized} "
    for alias in _ALIASES_BY_LENGTH:
        if len(alias) < 3:
            continue
        if f" {alias} " in padded:
            return ALIAS_INDEX[alias]
    return None


def suggest_places(query: str, limit: int = 5) -> list[Place]:
    """Return catalog places matching an autocomplete query, best first."""
    normalized = normalize_place(query)
    if not normalized or limit <= 0:
        return []
    scored: list[tuple[int, int, Place]] = []
    for place in PLACES:
        keys = [normalize_place(place.name), *(normalize_place(a) for a in place.aliases)]
        best: int | None = None
        for key in keys:
            if not key or normalized not in key:
                continue
            # 0 = alias starts with the query, 1 = word starts with it, 2 = contains it.
            if key.startswith(normalized):
                score = 0
            elif f" {normalized}" in key:
                score = 1
            else:
                score = 2
            # Short queries should not match the middle of an unrelated word.
            if len(normalized) <= 3 and score == 2:
                continue
            best = score if best is None else min(best, score)
        if best is not None:
            scored.append((best, len(place.name), place))
    scored.sort(key=lambda item: (item[0], item[1], item[2].name))
    return [place for _, _, place in scored[:limit]]


def hub_catalog() -> list[tuple[str, tuple[float, float], tuple[str, ...]]]:
    """Legacy tuple view used by ``geo.BISHKEK_HUB_CATALOG``."""
    return [(place.name, (place.lat, place.lng), place.aliases) for place in PLACES]


def catalog_records() -> list[dict[str, Any]]:
    """JSON-ready place list for GET /geo/places."""
    return [
        {
            "id": place.id,
            "name": place.name,
            "category": place.category,
            "lat": place.lat,
            "lng": place.lng,
            "aliases": list(place.aliases),
            "city": place.city,
            "show_in_hubs": place.show_in_hubs,
        }
        for place in PLACES
    ]


def validate_catalog() -> list[str]:
    """Return structural problems; empty list means the catalog is consistent."""
    errors: list[str] = []
    ids: set[str] = set()
    names: set[str] = set()
    coords: dict[tuple[float, float], str] = {}
    seen_aliases: dict[str, str] = {}

    for place in PLACES:
        if place.id in ids:
            errors.append(f"duplicate id: {place.id}")
        ids.add(place.id)

        normalized_name = normalize_place(place.name)
        if not normalized_name:
            errors.append(f"{place.id}: empty name")
        elif normalized_name in names:
            errors.append(f"duplicate name: {place.name}")
        names.add(normalized_name)

        if place.category not in CATEGORIES:
            errors.append(f"{place.id}: unknown category {place.category!r}")
        if place.show_in_hubs and place.category not in HUB_CATEGORIES:
            errors.append(f"{place.id}: hub category {place.category!r} is not shown in hubs")

        lat, lng = place.lat, place.lng
        if not (KG_BBOX[0] <= lat <= KG_BBOX[1] and KG_BBOX[2] <= lng <= KG_BBOX[3]):
            errors.append(f"{place.id}: coordinates outside Kyrgyzstan bbox ({lat}, {lng})")

        coord_key = (round(lat, 5), round(lng, 5))
        if coord_key in coords:
            errors.append(f"{place.id}: same coordinates as {coords[coord_key]}")
        coords[coord_key] = place.id

        for raw in (place.name, *place.aliases):
            alias = normalize_place(raw)
            if not alias:
                errors.append(f"{place.id}: empty alias")
                continue
            owner = seen_aliases.get(alias)
            if owner and owner != place.id:
                errors.append(f"alias {alias!r} is shared by {owner} and {place.id}")
            seen_aliases[alias] = place.id

        resolved = find_place(place.name)
        if resolved is None or resolved.id != place.id:
            errors.append(f"{place.id}: name does not resolve to itself")

    if not any(place.show_in_hubs for place in PLACES):
        errors.append("no places marked show_in_hubs")
    return errors
