"""Single source of truth for trip matching.

``GET /trips/matches`` and the inquiry permission check both call
``match_trip_pair``.  Search builds a lightweight ``MatchQuery`` from its
parameters; permissions pass the saved driver/passenger trips.  The function
applies the same role, status, date, seat, time, and route rules in both paths.

Search also has to pick the searcher's own trip, because that trip supplies the
seats, route, date and time.  ``is_own_listing`` and ``select_own_trip`` make
that choice with the same route matcher, so a differently spelled address, a
second similar listing or an invalid ``my_trip_id`` cannot make the list and the
first-message check disagree.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol

from geo import evaluate_trip_match, resolve_coords
from time_utils import get_bishkek_today_str, parse_time_minutes

MAX_MATCH_TIME_DIFF_MINUTES = 30
OPEN_MATCH_STATUSES = ("active", "scheduled")
# A trip in any of these statuses can be the one its owner writes from.
INQUIRY_STATUSES = ("active", "scheduled", "matched", "in_progress")
DEFAULT_DRIVER_SEATS = 3
DEFAULT_PASSENGER_SEATS = 1


def default_seats(role: str) -> int:
    """Default seat count for a role, matching models.Trip defaults."""
    return DEFAULT_DRIVER_SEATS if role == "driver" else DEFAULT_PASSENGER_SEATS


class TripLike(Protocol):
    role: str
    origin: str
    destination: str
    time: str
    date: Optional[str]
    origin_lat: Optional[float]
    origin_lng: Optional[float]
    dest_lat: Optional[float]
    dest_lng: Optional[float]
    seats: Optional[int]
    seats_taken: Optional[int]
    status: str


class SavedTrip(TripLike, Protocol):
    id: int


@dataclass(frozen=True)
class MatchQuery:
    """Search criteria shaped like a trip, so it can use the same matcher."""

    role: str
    origin: str
    destination: str
    time: str
    date: Optional[str] = None
    origin_lat: Optional[float] = None
    origin_lng: Optional[float] = None
    dest_lat: Optional[float] = None
    dest_lng: Optional[float] = None
    seats: Optional[int] = None
    seats_taken: int = 0
    status: str = "active"


@dataclass(frozen=True)
class MatchResult:
    matched: bool
    match_type: Optional[str] = None
    detour_km: Optional[float] = None
    time_diff_minutes: int = 0


def _circular_time_diff(first: str, second: str) -> int:
    first_minutes = parse_time_minutes(first)
    second_minutes = parse_time_minutes(second)
    if first_minutes is None or second_minutes is None:
        return 0
    diff = abs(first_minutes - second_minutes)
    return min(diff, 1440 - diff)


def _linear_time_diff(first: str, second: str) -> int:
    """Linear minute difference when both trips share an explicit calendar date."""
    first_minutes = parse_time_minutes(first)
    second_minutes = parse_time_minutes(second)
    if first_minutes is None or second_minutes is None:
        return 0
    return abs(first_minutes - second_minutes)


def free_seats(trip: TripLike) -> int:
    """Return remaining open seats for drivers or requested seats for passengers."""
    if trip.role == "driver":
        total = trip.seats if trip.seats is not None else DEFAULT_DRIVER_SEATS
        taken = trip.seats_taken or 0
        return max(0, total - taken)
    return trip.seats if trip.seats is not None else DEFAULT_PASSENGER_SEATS


def _seats_match(searcher: TripLike, candidate: TripLike) -> bool:
    """Seat rule shared by the matches query and first-inquiry permission."""
    if searcher.role == "driver":
        return free_seats(candidate) <= free_seats(searcher)
    return free_seats(candidate) >= free_seats(searcher)


def route_matches(
    searcher: TripLike,
    candidate: TripLike,
    *,
    searcher_origin_coords: Optional[tuple[float, float]] = None,
    searcher_dest_coords: Optional[tuple[float, float]] = None,
    candidate_origin_coords: Optional[tuple[float, float]] = None,
    candidate_dest_coords: Optional[tuple[float, float]] = None,
) -> MatchResult:
    """Route and time rules only, shared by match search and own-trip lookup."""
    matched, match_type, detour_km = evaluate_trip_match(
        searcher_role=searcher.role,
        searcher_origin=searcher.origin,
        searcher_dest=searcher.destination,
        candidate_origin=candidate.origin,
        candidate_dest=candidate.destination,
        searcher_origin_coords=searcher_origin_coords
        or resolve_coords(searcher.origin, searcher.origin_lat, searcher.origin_lng),
        searcher_dest_coords=searcher_dest_coords
        or resolve_coords(searcher.destination, searcher.dest_lat, searcher.dest_lng),
        candidate_origin_coords=candidate_origin_coords
        or resolve_coords(candidate.origin, candidate.origin_lat, candidate.origin_lng),
        candidate_dest_coords=candidate_dest_coords
        or resolve_coords(candidate.destination, candidate.dest_lat, candidate.dest_lng),
    )
    if not matched:
        return MatchResult(False)

    same_explicit_date = bool(searcher.date and candidate.date and searcher.date == candidate.date)
    time_diff = (
        _linear_time_diff(searcher.time, candidate.time)
        if same_explicit_date
        else _circular_time_diff(searcher.time, candidate.time)
    )
    if time_diff > MAX_MATCH_TIME_DIFF_MINUTES:
        return MatchResult(False)

    return MatchResult(
        matched=True,
        match_type=match_type,
        detour_km=detour_km,
        time_diff_minutes=time_diff,
    )


def match_trip_pair(
    searcher: TripLike,
    candidate: TripLike,
    *,
    searcher_origin_coords: Optional[tuple[float, float]] = None,
    searcher_dest_coords: Optional[tuple[float, float]] = None,
    candidate_origin_coords: Optional[tuple[float, float]] = None,
    candidate_dest_coords: Optional[tuple[float, float]] = None,
) -> MatchResult:
    """Return whether the candidate is one of the searcher's matches."""
    if candidate.role == searcher.role:
        return MatchResult(False)
    if candidate.status not in OPEN_MATCH_STATUSES:
        return MatchResult(False)

    today = get_bishkek_today_str()
    if candidate.date and candidate.date < today:
        return MatchResult(False)
    if searcher.date and candidate.date and searcher.date != candidate.date:
        return MatchResult(False)
    if not _seats_match(searcher, candidate):
        return MatchResult(False)

    return route_matches(
        searcher,
        candidate,
        searcher_origin_coords=searcher_origin_coords,
        searcher_dest_coords=searcher_dest_coords,
        candidate_origin_coords=candidate_origin_coords,
        candidate_dest_coords=candidate_dest_coords,
    )


def trip_pair_matches(
    searcher_trip: TripLike,
    candidate_trip: TripLike,
    *,
    searcher_origin_coords: Optional[tuple[float, float]] = None,
    searcher_dest_coords: Optional[tuple[float, float]] = None,
    candidate_origin_coords: Optional[tuple[float, float]] = None,
    candidate_dest_coords: Optional[tuple[float, float]] = None,
) -> bool:
    """True when the candidate trip appears in the searcher trip's matches."""
    return match_trip_pair(
        searcher_trip,
        candidate_trip,
        searcher_origin_coords=searcher_origin_coords,
        searcher_dest_coords=searcher_dest_coords,
        candidate_origin_coords=candidate_origin_coords,
        candidate_dest_coords=candidate_dest_coords,
    ).matched


def is_own_listing(query: TripLike, trip: TripLike) -> bool:
    """True when ``trip`` is one of the searcher's own listings for ``query``.

    Labels are compared by route geometry, not by string equality: "Асанбай"
    and "мкр. Асанбай" resolve to the same hub and must describe one listing.
    Only statuses the owner can write from are accepted, so the chosen trip is
    always a trip the first-message check can also use.
    """
    if trip.status not in INQUIRY_STATUSES:
        return False
    if trip.role == "driver" and free_seats(trip) <= 0:
        return False
    today = get_bishkek_today_str()
    if trip.date and trip.date < today:
        return False
    if query.date and trip.date and query.date != trip.date:
        return False
    return route_matches(query, trip).matched


def query_from_trip(trip: TripLike) -> MatchQuery:
    """Use a saved trip verbatim as the search searcher."""
    return MatchQuery(
        role=trip.role,
        origin=trip.origin,
        destination=trip.destination,
        time=trip.time,
        date=trip.date,
        origin_lat=trip.origin_lat,
        origin_lng=trip.origin_lng,
        dest_lat=trip.dest_lat,
        dest_lng=trip.dest_lng,
        seats=trip.seats or default_seats(trip.role),
        seats_taken=trip.seats_taken or 0,
        status=trip.status,
    )


def select_own_trip(
    own_trips: list[SavedTrip], query: TripLike
) -> Optional[SavedTrip]:
    """Pick the saved trip an unpinned search should be answered from.

    The picked trip becomes the whole search context, so permission from it
    matches the result list.  The choice is deterministic: the fewest remaining
    seats for a driver and the largest party for a passenger, with id breaking ties.
    """
    matching = [trip for trip in own_trips if is_own_listing(query, trip)]
    if not matching:
        return None
    if query.role == "driver":
        return min(
            matching, key=lambda trip: (free_seats(trip), trip.id)
        )
    return min(
        matching,
        key=lambda trip: (-(trip.seats or DEFAULT_PASSENGER_SEATS), trip.id),
    )
