"""Integrity and HTTP tests for the single Bishkek/Chuy place catalog."""
from __future__ import annotations

import os

os.environ["DATABASE_URL"] = "sqlite:///./_test_birge.db"
os.environ["RENDER_EXTERNAL_URL"] = ""
os.environ["ENVIRONMENT"] = "test"
os.environ["ADMIN_PHONES"] = "+996555000001"

from fastapi.testclient import TestClient

import auth
import database
import geo
import main
import models
import places


def _setup_user() -> tuple[int, str]:
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    db = database.SessionLocal()
    try:
        user = models.User(name="Places Tester", phone="+996555220001")
        db.add(user)
        db.commit()
        db.refresh(user)
        token = auth.create_access_token({"sub": str(user.id), "ver": user.token_version or 0})
        return user.id, token
    finally:
        db.close()


def test_catalog_is_structurally_valid():
    assert places.validate_catalog() == []
    assert sum(place.show_in_hubs for place in places.PLACES) == 32
    assert "education" in places.HUB_CATEGORIES
    assert "chuy" not in places.HUB_CATEGORIES
    # Core city districts/universities/bazaars are surfaced; intercity suburbs are not.
    hub_ids = {place.id for place in places.PLACES if place.show_in_hubs}
    for required in ("mkr7", "mkr12", "kok_zhar", "orto_say", "auca", "knu", "krsu", "ktu_manas", "archa_beshik", "ak_ordo", "polytech", "bgu"):
        assert required in hub_ids, required
    for suburb in ("tokmok", "kara_balta", "kant", "sokuluk", "manas"):
        assert suburb not in hub_ids, suburb
    assert places.find_place("Политех").id != places.find_place("БГУ").id


def test_every_name_and_alias_resolves_to_its_own_place():
    for place in places.PLACES:
        for alias in (place.name, *place.aliases):
            resolved = places.find_place(alias)
            assert resolved is not None, (place.id, alias)
            assert resolved.id == place.id, (place.id, alias, resolved.id)


def test_street_and_district_names_do_not_collide():
    # "Проспект Чуй" used to resolve to ЦУМ because of a bad alias.
    assert places.find_place("Проспект Чуй") is None
    assert geo.geocode_bishkek("Проспект Чуй") is None
    assert places.find_place("Аламедин-1").id == "alamedin1"
    assert places.find_place("Аламединский базар").id == "alamedin_bazar"


def test_kok_zhar_is_no_longer_duplicated():
    results = geo.suggest_local_hubs("Кок-Жар")
    assert [row["label"] for row in results] == ["Кок-Жар"]


def test_places_endpoint_requires_auth_and_returns_the_catalog():
    _, token = _setup_user()
    client = TestClient(main.app)

    assert client.get("/geo/places").status_code == 401

    response = client.get("/geo/places", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    rows = response.json()
    assert len(rows) == len(places.PLACES)
    assert {row["id"] for row in rows} >= {"tsum", "auca", "gkb1", "mkr12"}
    assert all(row["lat"] and row["lng"] for row in rows)


def test_broad_single_word_aliases_do_not_hijack_streets():
    for raw in ("ул. Манас 5", "Отель Плаза", "площадь у дома", "магистраль"):
        assert places.find_place(raw) is None, raw
