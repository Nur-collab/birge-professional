import os

# Тестовая БД должна быть выбрана до импорта main/database.
os.environ["DATABASE_URL"] = "sqlite:///./_test_birge.db"
os.environ["RENDER_EXTERNAL_URL"] = ""
os.environ["ENVIRONMENT"] = "test"
os.environ["ADMIN_PHONES"] = "+996555000001"

import asyncio
import unittest
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import event

import auth
import database
import models
import schemas
import main
from routers.trip_requests import respond_to_request, send_trip_request
from routers.trips import (
    cancel_trip,
    create_trip_ws_ticket,
    find_matches,
    get_trip_payment,
    send_trip_message,
    update_trip_status,
)
from routers.users import read_scheduled_trips
from routers.users_privacy import delete_current_user_account


class FlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        database.Base.metadata.drop_all(bind=database.engine)
        database.Base.metadata.create_all(bind=database.engine)

    def setUp(self):
        self.db = database.SessionLocal()
        self.db.query(models.AuditLog).delete()
        self.db.query(models.ChatMessage).delete()
        self.db.query(models.TripRequest).delete()
        self.db.query(models.Review).delete()
        self.db.query(models.Trip).delete()
        self.db.query(models.User).delete()
        self.db.commit()

        self.driver = models.User(
            name="Driver",
            phone="+996555000001",
            payment_bank="MBank",
            payment_details="+996555000001",
        )
        self.passenger = models.User(name="Passenger", phone="+996555000002")
        self.outsider = models.User(name="Outsider", phone="+996555000003")
        self.db.add_all([self.driver, self.passenger, self.outsider])
        self.db.commit()
        for user in (self.driver, self.passenger, self.outsider):
            self.db.refresh(user)

        self.today = main.get_bishkek_today_str()
        self.tomorrow = (
            datetime.strptime(self.today, "%Y-%m-%d") + timedelta(days=1)
        ).strftime("%Y-%m-%d")

    def tearDown(self):
        self.db.close()

    def _trip(self, user, *, role="driver", trip_date=None, status="active", seats=None, seats_taken=0):
        resolved_seats = seats if seats is not None else (1 if role == "passenger" else 3)
        trip = models.Trip(
            user_id=user.id,
            role=role,
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date=trip_date,
            status=status,
            seats=resolved_seats,
            seats_taken=seats_taken,
        )
        self.db.add(trip)
        self.db.commit()
        self.db.refresh(trip)
        return trip

    def _request(self, trip, requester, *, requester_trip=None, status="pending"):
        req = models.TripRequest(
            trip_id=trip.id,
            requester_trip_id=requester_trip.id if requester_trip else None,
            requester_id=requester.id,
            driver_id=trip.user_id,
            status=status,
        )
        self.db.add(req)
        self.db.commit()
        self.db.refresh(req)
        return req

    def _route_db(self):
        """Return a short-lived session matching FastAPI's per-request Depends(get_db)."""
        return database.SessionLocal()

    def test_passenger_cannot_set_matched(self):
        trip = self._trip(self.driver, trip_date=self.today)
        with self.assertRaises(HTTPException) as ctx:
            with self._route_db() as route_db:
                asyncio.run(update_trip_status(
                    trip.id,
                    schemas.TripStatusUpdate(status="matched"),
                    current_user=self.passenger,
                    db=route_db,
                ))
        self.assertEqual(ctx.exception.status_code, 403)

    def test_future_scheduled_trip_stays_scheduled_when_full(self):
        trip = self._trip(self.driver, trip_date=self.tomorrow, status="scheduled", seats=1)
        passenger_trip = self._trip(self.passenger, role="passenger", trip_date=self.tomorrow, status="scheduled")
        req = self._request(trip, self.passenger, requester_trip=passenger_trip)
        other_req = self._request(trip, self.outsider, status="pending")

        with self._route_db() as route_db:
            asyncio.run(respond_to_request(
                req.id,
                schemas.TripRequestStatusUpdate(status="accepted"),
                current_user=self.driver,
                db=route_db,
            ))

        self.db.refresh(trip)
        self.db.refresh(passenger_trip)
        self.db.refresh(other_req)
        self.assertEqual(trip.status, "scheduled")
        self.assertEqual(passenger_trip.status, "scheduled")
        self.assertEqual(other_req.status, "declined")

        scheduled = read_scheduled_trips(current_user=self.driver, db=self.db)
        self.assertTrue(any(item["trip_id"] == trip.id for item in scheduled))

        matches = find_matches(
            role="passenger",
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date=self.tomorrow,
            current_user=self.outsider,
            db=self.db,
        )
        self.assertFalse(any(m.id == trip.id for m in matches))

    def test_stale_accept_cannot_double_count_seats(self):
        trip = self._trip(self.driver, trip_date=self.today, seats=3)
        passenger_trip = self._trip(self.passenger, role="passenger", trip_date=self.today)
        req = self._request(trip, self.passenger, requester_trip=passenger_trip, status="pending")

        stale_db = database.SessionLocal()
        try:
            stale_driver = stale_db.get(models.User, self.driver.id)
            stale_req = stale_db.query(models.TripRequest).filter_by(id=req.id).first()
            self.assertEqual(stale_req.status, "pending")

            # Другой воркер уже принял эту заявку и занял одно место.
            winner_db = database.SessionLocal()
            try:
                winner_req = winner_db.get(models.TripRequest, req.id)
                winner_trip = winner_db.get(models.Trip, trip.id)
                winner_req.status = "accepted"
                winner_trip.seats_taken = 1
                winner_db.commit()
            finally:
                winner_db.close()

            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(respond_to_request(
                    req.id,
                    schemas.TripRequestStatusUpdate(status="accepted"),
                    current_user=stale_driver,
                    db=stale_db,
                ))
            self.assertEqual(ctx.exception.status_code, 400)
            stale_db.rollback()
        finally:
            stale_db.close()

        self.db.expire_all()
        self.assertEqual(self.db.get(models.Trip, trip.id).seats_taken, 1)
        self.assertEqual(self.db.get(models.TripRequest, req.id).status, "accepted")

    def test_accept_locks_driver_then_passenger_then_request(self):
        """Accept must not lock the request before the passenger search trip."""
        trip = self._trip(self.driver, trip_date=self.today, seats=3)
        passenger_trip = self._trip(
            self.passenger,
            role="passenger",
            trip_date=self.today,
        )
        req = self._request(trip, self.passenger, requester_trip=passenger_trip)

        statements: list[tuple[str, object, bool]] = []

        def capture(_conn, _cursor, statement, parameters, context, _executemany):
            if not statement.lstrip().upper().startswith("SELECT"):
                return
            compiled = getattr(context, "compiled", None)
            selectable = getattr(compiled, "statement", None)
            locked = getattr(selectable, "_for_update_arg", None) is not None
            statements.append((statement, parameters, locked))

        event.listen(database.engine, "before_cursor_execute", capture)
        try:
            with self._route_db() as route_db:
                asyncio.run(respond_to_request(
                    req.id,
                    schemas.TripRequestStatusUpdate(status="accepted"),
                    current_user=self.driver,
                    db=route_db,
                ))
        finally:
            event.remove(database.engine, "before_cursor_execute", capture)

        def parameter_ids(parameters) -> set[int]:
            values = parameters.values() if isinstance(parameters, dict) else parameters
            ids = set()
            for value in values or ():
                try:
                    ids.add(int(value))
                except (TypeError, ValueError):
                    continue
            return ids

        def select_index(table: str, row_id: int, after: int = -1, *, locked: bool) -> int:
            for index, (statement, parameters, has_lock) in enumerate(statements):
                if index <= after:
                    continue
                if f"from {table}" not in statement.lower():
                    continue
                if has_lock != locked or row_id not in parameter_ids(parameters):
                    continue
                return index
            self.fail(
                f"{table} SELECT for id={row_id} (locked={locked}) "
                f"after {after} not found"
            )

        driver_index = select_index("trips", trip.id, locked=True)
        passenger_index = select_index(
            "trips", passenger_trip.id, after=driver_index, locked=True
        )
        request_index = select_index(
            "trip_requests", req.id, after=passenger_index, locked=True
        )

        self.assertLess(driver_index, passenger_index)
        self.assertLess(passenger_index, request_index)

    def test_stale_accept_cannot_overbook_last_seat(self):
        trip = self._trip(self.driver, trip_date=self.today, seats=1)
        passenger_trip = self._trip(self.passenger, role="passenger", trip_date=self.today)
        outsider_trip = self._trip(self.outsider, role="passenger", trip_date=self.today)
        first_req = self._request(trip, self.passenger, requester_trip=passenger_trip, status="pending")
        second_req = self._request(trip, self.outsider, requester_trip=outsider_trip, status="pending")

        stale_db = database.SessionLocal()
        try:
            stale_driver = stale_db.get(models.User, self.driver.id)
            stale_req = stale_db.query(models.TripRequest).filter_by(id=second_req.id).first()
            stale_trip = stale_db.get(models.Trip, trip.id)
            self.assertEqual(stale_req.status, "pending")
            self.assertEqual(stale_trip.seats_taken, 0)

            # Первый пассажир занимает последнее место; второй запрос
            # автоматически отклоняется.
            with self._route_db() as route_db:
                asyncio.run(respond_to_request(
                    first_req.id,
                    schemas.TripRequestStatusUpdate(status="accepted"),
                    current_user=self.driver,
                    db=route_db,
                ))

            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(respond_to_request(
                    second_req.id,
                    schemas.TripRequestStatusUpdate(status="accepted"),
                    current_user=stale_driver,
                    db=stale_db,
                ))
            self.assertEqual(ctx.exception.status_code, 400)
            stale_db.rollback()
        finally:
            stale_db.close()

        self.db.expire_all()
        self.assertEqual(self.db.get(models.Trip, trip.id).seats_taken, 1)
        self.assertEqual(self.db.get(models.TripRequest, first_req.id).status, "accepted")
        self.assertEqual(self.db.get(models.TripRequest, second_req.id).status, "declined")

    def test_stale_accept_cannot_book_completed_trip(self):
        trip = self._trip(self.driver, trip_date=self.today, seats=3)
        passenger_trip = self._trip(self.passenger, role="passenger", trip_date=self.today)
        req = self._request(trip, self.passenger, requester_trip=passenger_trip, status="pending")

        stale_db = database.SessionLocal()
        try:
            stale_driver = stale_db.get(models.User, self.driver.id)
            stale_req = stale_db.query(models.TripRequest).filter_by(id=req.id).first()
            stale_trip = stale_db.get(models.Trip, trip.id)
            self.assertEqual(stale_req.status, "pending")
            self.assertEqual(stale_trip.status, "active")

            # Водитель завершает поездку, пока accept ещё держит старые строки.
            with self._route_db() as route_db:
                asyncio.run(update_trip_status(
                    trip.id,
                    schemas.TripStatusUpdate(status="completed"),
                    current_user=self.driver,
                    db=route_db,
                ))

            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(respond_to_request(
                    req.id,
                    schemas.TripRequestStatusUpdate(status="accepted"),
                    current_user=stale_driver,
                    db=stale_db,
                ))
            self.assertEqual(ctx.exception.status_code, 400)
            stale_db.rollback()
        finally:
            stale_db.close()

        self.db.expire_all()
        completed_trip = self.db.get(models.Trip, trip.id)
        self.assertEqual(completed_trip.status, "completed")
        self.assertEqual(completed_trip.seats_taken, 0)
        self.assertEqual(self.db.get(models.TripRequest, req.id).status, "declined")

    def test_parallel_passenger_cancellations_do_not_lose_seat_decrement(self):
        trip = self._trip(
            self.driver,
            trip_date=self.today,
            status="matched",
            seats=2,
            seats_taken=2,
        )
        passenger_trip = self._trip(
            self.passenger,
            role="passenger",
            trip_date=self.today,
            status="matched",
        )
        req = self._request(
            trip,
            self.passenger,
            requester_trip=passenger_trip,
            status="accepted",
        )
        other_req = self._request(trip, self.outsider, status="accepted")

        stale_db = database.SessionLocal()
        try:
            stale_passenger = stale_db.get(models.User, self.passenger.id)
            # Держим устаревший снимок поездки с двумя занятыми местами.
            stale_trip = stale_db.get(models.Trip, trip.id)
            self.assertEqual(stale_trip.seats_taken, 2)

            # Второй пассажир отменяется первым: мест становится одно.
            with self._route_db() as route_db:
                asyncio.run(update_trip_status(
                    trip.id,
                    schemas.TripStatusUpdate(status="passenger_cancelled"),
                    current_user=self.outsider,
                    db=route_db,
                ))

            asyncio.run(update_trip_status(
                trip.id,
                schemas.TripStatusUpdate(status="passenger_cancelled"),
                current_user=stale_passenger,
                db=stale_db,
            ))
        finally:
            stale_db.close()

        self.db.expire_all()
        self.assertEqual(self.db.get(models.Trip, trip.id).seats_taken, 0)
        self.assertEqual(self.db.get(models.TripRequest, req.id).status, "cancelled")
        self.assertEqual(self.db.get(models.TripRequest, other_req.id).status, "cancelled")

    def test_parallel_search_trip_deletions_do_not_lose_seat_decrement(self):
        trip = self._trip(
            self.driver,
            trip_date=self.today,
            status="matched",
            seats=2,
            seats_taken=2,
        )
        first_search = self._trip(
            self.passenger,
            role="passenger",
            trip_date=self.today,
            status="matched",
        )
        second_search = self._trip(
            self.outsider,
            role="passenger",
            trip_date=self.today,
            status="matched",
        )
        first_req = self._request(
            trip,
            self.passenger,
            requester_trip=first_search,
            status="accepted",
        )
        self._request(
            trip,
            self.outsider,
            requester_trip=second_search,
            status="accepted",
        )
        first_req_id = first_req.id
        first_search_id = first_search.id
        second_search_id = second_search.id

        stale_db = database.SessionLocal()
        try:
            stale_passenger = stale_db.get(models.User, self.passenger.id)
            stale_trip = stale_db.get(models.Trip, trip.id)
            self.assertEqual(stale_trip.seats_taken, 2)

            with self._route_db() as route_db:
                asyncio.run(cancel_trip(
                    second_search_id,
                    current_user=self.outsider,
                    db=route_db,
                ))
            asyncio.run(cancel_trip(
                first_search_id,
                current_user=stale_passenger,
                db=stale_db,
            ))
        finally:
            stale_db.close()

        self.db.expire_all()
        self.assertEqual(self.db.get(models.Trip, trip.id).seats_taken, 0)
        self.assertEqual(self.db.get(models.TripRequest, first_req_id).status, "cancelled")
        self.assertEqual(self.db.get(models.Trip, first_search_id).status, "cancelled")
        self.assertEqual(self.db.get(models.Trip, second_search_id).status, "cancelled")

    def test_account_deletion_does_not_lose_parallel_seat_release(self):
        trip = self._trip(
            self.driver,
            trip_date=self.today,
            status="matched",
            seats=2,
            seats_taken=2,
        )
        first_search = self._trip(
            self.passenger,
            role="passenger",
            trip_date=self.today,
            status="matched",
        )
        second_search = self._trip(
            self.outsider,
            role="passenger",
            trip_date=self.today,
            status="matched",
        )
        first_req = self._request(
            trip,
            self.passenger,
            requester_trip=first_search,
            status="accepted",
        )
        self._request(
            trip,
            self.outsider,
            requester_trip=second_search,
            status="accepted",
        )

        stale_db = database.SessionLocal()
        try:
            stale_passenger = stale_db.get(models.User, self.passenger.id)
            stale_trip = stale_db.get(models.Trip, trip.id)
            self.assertEqual(stale_trip.seats_taken, 2)

            with self._route_db() as route_db:
                asyncio.run(cancel_trip(
                    second_search.id,
                    current_user=self.outsider,
                    db=route_db,
                ))
            asyncio.run(delete_current_user_account(
                current_user=stale_passenger,
                db=stale_db,
            ))
        finally:
            stale_db.close()

        self.db.expire_all()
        self.assertEqual(self.db.get(models.Trip, trip.id).seats_taken, 0)
        self.assertEqual(self.db.get(models.TripRequest, first_req.id).status, "cancelled")
        self.assertEqual(self.db.get(models.Trip, first_search.id).status, "cancelled")

    def test_review_requires_completed_trip(self):
        trip = self._trip(self.driver, trip_date=self.tomorrow, status="scheduled")
        passenger_trip = self._trip(self.passenger, role="passenger", trip_date=self.tomorrow, status="scheduled")
        req = self._request(trip, self.passenger, requester_trip=passenger_trip, status="accepted")

        with self.assertRaises(HTTPException) as ctx:
            main.create_review(
                schemas.ReviewCreate(user_id=self.driver.id, rating=5, text="early", trip_id=trip.id),
                current_user=self.passenger,
                db=self.db,
            )
        self.assertEqual(ctx.exception.status_code, 403)

        req.status = "completed"
        trip.status = "completed"
        trip.date = self.today
        self.db.commit()

        review = main.create_review(
            schemas.ReviewCreate(user_id=self.driver.id, rating=5, text="later", trip_id=trip.id),
            current_user=self.passenger,
            db=self.db,
        )
        self.assertEqual(review.rating, 5)

    def test_foreign_requester_trip_id_rejected(self):
        driver_trip = self._trip(self.driver, trip_date=self.today)
        foreign_trip = self._trip(self.outsider, role="passenger", trip_date=self.today)

        with self.assertRaises(HTTPException) as ctx:
            with self._route_db() as route_db:
                asyncio.run(send_trip_request(
                    schemas.TripRequestCreate(trip_id=driver_trip.id, requester_trip_id=foreign_trip.id),
                    current_user=self.passenger,
                    db=route_db,
                ))
        self.assertEqual(ctx.exception.status_code, 403)

    def test_owner_schema_keeps_payment_fields(self):
        payload = schemas.User.model_validate(self.driver).model_dump()
        self.assertEqual(payload["payment_bank"], self.driver.payment_bank)
        self.assertEqual(payload["payment_details"], self.driver.payment_details)
        self.assertEqual(payload["reviews"], [])

    def test_public_trip_payload_has_no_payment_fields(self):
        trip = self._trip(self.driver, trip_date=self.today)
        payload = schemas.Trip.model_validate(trip).model_dump()
        self.assertIsNotNone(payload.get("user"))
        self.assertNotIn("payment_bank", payload["user"])
        self.assertNotIn("payment_details", payload["user"])

    def test_payment_only_for_participants(self):
        trip = self._trip(self.driver, trip_date=self.today)
        self._request(trip, self.passenger, status="accepted")

        payment = get_trip_payment(trip.id, current_user=self.passenger, db=self.db)
        self.assertEqual(payment["payment_bank"], self.driver.payment_bank)
        self.assertEqual(payment["payment_details"], self.driver.payment_details)
        self.assertNotIn("phone", payment)
        self.assertEqual(
            self.db.query(models.AuditLog).filter_by(
                action="payment.view", entity_id=trip.id, actor_id=self.passenger.id
            ).count(),
            1,
        )

        with self.assertRaises(HTTPException) as ctx:
            get_trip_payment(trip.id, current_user=self.outsider, db=self.db)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_driver_cancel_syncs_requests_and_passenger_trip(self):
        trip = self._trip(self.driver, trip_date=self.today, status="matched", seats=1, seats_taken=1)
        passenger_trip = self._trip(self.passenger, role="passenger", trip_date=self.today, status="matched")
        req = self._request(trip, self.passenger, requester_trip=passenger_trip, status="accepted")

        with self._route_db() as route_db:
            asyncio.run(update_trip_status(
                trip.id,
                schemas.TripStatusUpdate(status="cancelled"),
                current_user=self.driver,
                db=route_db,
            ))

        self.db.refresh(trip)
        self.db.refresh(req)
        self.db.refresh(passenger_trip)
        self.assertEqual(trip.status, "cancelled")
        self.assertEqual(trip.seats_taken, 0)
        self.assertEqual(req.status, "cancelled")
        self.assertEqual(passenger_trip.status, "active")
        self.assertEqual(
            self.db.query(models.AuditLog).filter_by(
                action="trip.status_changed", entity_id=trip.id, actor_id=self.driver.id
            ).count(),
            1,
        )

    def test_access_and_refresh_tokens_are_separated(self):
        access = auth.create_access_token({"sub": str(self.driver.id)})
        refresh = auth.create_refresh_token({"sub": str(self.driver.id)})

        self.assertEqual(auth.verify_token(access), self.driver.id)
        self.assertIsNone(auth.verify_token(refresh))
        self.assertEqual(auth.verify_refresh_token(refresh), self.driver.id)
        self.assertIsNone(auth.verify_refresh_token(access))

    def test_ws_ticket_is_bound_to_trip(self):
        trip = self._trip(self.driver, trip_date=self.today)
        ticket = auth.create_ws_ticket(self.passenger.id, trip.id)

        self.assertEqual(auth.verify_ws_ticket(ticket, trip.id), self.passenger.id)
        self.assertIsNone(auth.verify_ws_ticket(ticket, trip.id + 1))
        access = auth.create_access_token({"sub": str(self.passenger.id)})
        self.assertIsNone(auth.verify_ws_ticket(access, trip.id))

    def test_admin_guard_rejects_regular_user(self):
        self.assertEqual(main.get_current_admin(self.driver).id, self.driver.id)
        with self.assertRaises(HTTPException) as ctx:
            main.get_current_admin(self.passenger)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_ws_ticket_endpoint_checks_participant(self):
        trip = self._trip(self.driver, trip_date=self.today)
        self._request(trip, self.passenger, status="accepted")

        payload = create_trip_ws_ticket(trip.id, current_user=self.passenger, db=self.db)
        self.assertIn("ticket", payload)
        self.assertEqual(auth.verify_ws_ticket(payload["ticket"], trip.id), self.passenger.id)

        with self.assertRaises(HTTPException) as ctx:
            create_trip_ws_ticket(trip.id, current_user=self.outsider, db=self.db)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_chat_requires_participant_and_saves_message(self):
        trip = self._trip(self.driver, trip_date=self.today)
        self._request(trip, self.passenger, status="accepted")

        with self._route_db() as route_db:
            message = asyncio.run(send_trip_message(
                trip.id,
                schemas.ChatMessageInput(text="Привет"),
                current_user=self.passenger,
                db=route_db,
            ))
        self.assertEqual(message.text, "Привет")
        self.assertEqual(self.db.query(models.ChatMessage).count(), 1)

        with self.assertRaises(HTTPException) as ctx:
            with self._route_db() as route_db:
                asyncio.run(send_trip_message(
                    trip.id,
                    schemas.ChatMessageInput(text="Чужой"),
                    current_user=self.outsider,
                    db=route_db,
                ))
        self.assertEqual(ctx.exception.status_code, 403)

    def test_cleanup_stale_trips_auto_completes_driver_with_passengers(self):
        yesterday = (datetime.strptime(self.today, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
        driver_trip = self._trip(self.driver, trip_date=yesterday, status="active", seats=3, seats_taken=1)
        passenger_trip = self._trip(self.passenger, role="passenger", trip_date=yesterday, status="active")
        req = self._request(driver_trip, self.passenger, requester_trip=passenger_trip, status="accepted")

        stats = main.cleanup_stale_trips(self.db)
        self.db.refresh(driver_trip)
        self.db.refresh(passenger_trip)
        self.db.refresh(req)

        self.assertEqual(driver_trip.status, "completed")
        self.assertEqual(passenger_trip.status, "completed")
        self.assertEqual(req.status, "completed")
        self.assertEqual(stats["completed_driver_trips"], 1)

    def test_cleanup_stale_trips_cancels_empty_driver_trip(self):
        yesterday = (datetime.strptime(self.today, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
        driver_trip = self._trip(self.driver, trip_date=yesterday, status="active", seats=3, seats_taken=0)
        pending_req = self._request(driver_trip, self.passenger, status="pending")

        stats = main.cleanup_stale_trips(self.db)
        self.db.refresh(driver_trip)
        self.db.refresh(pending_req)

        self.assertEqual(driver_trip.status, "cancelled")
        self.assertEqual(pending_req.status, "declined")
        self.assertEqual(stats["cancelled_driver_trips"], 1)
        self.assertEqual(stats["declined_stale_requests"], 1)

    def test_cleanup_stale_trips_ignores_future_scheduled_trip(self):
        driver_trip = self._trip(self.driver, trip_date=self.tomorrow, status="scheduled", seats=3, seats_taken=1)
        passenger_trip = self._trip(self.passenger, role="passenger", trip_date=self.tomorrow, status="scheduled")
        req = self._request(driver_trip, self.passenger, requester_trip=passenger_trip, status="accepted")

        stats = main.cleanup_stale_trips(self.db)
        self.db.refresh(driver_trip)
        self.db.refresh(passenger_trip)
        self.db.refresh(req)

        self.assertEqual(driver_trip.status, "scheduled")
        self.assertEqual(passenger_trip.status, "scheduled")
        self.assertEqual(req.status, "accepted")
        self.assertEqual(stats["completed_driver_trips"], 0)
        self.assertEqual(stats["cancelled_driver_trips"], 0)

    def test_cleanup_stale_trips_filters_candidates_in_sql(self):
        from sqlalchemy import event

        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        yesterday = (datetime.strptime(self.today, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
        future_date = (datetime.strptime(self.today, "%Y-%m-%d") + timedelta(days=30)).strftime("%Y-%m-%d")
        old_created = now_utc - timedelta(days=30)
        future_trips = [
            models.Trip(
                user_id=self.driver.id,
                role="driver",
                origin="Ала-Арча",
                destination="ЦУМ",
                time="08:15",
                date=future_date,
                status="scheduled",
                seats=3,
                seats_taken=0,
                created_at=old_created,
            )
            for _ in range(25)
        ]
        future_passenger = models.Trip(
            user_id=self.passenger.id,
            role="passenger",
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date=future_date,
            status="scheduled",
            seats=1,
            seats_taken=0,
            created_at=old_created,
        )
        recent_legacy = models.Trip(
            user_id=self.passenger.id,
            role="passenger",
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date=None,
            status="active",
            seats=1,
            seats_taken=0,
            created_at=now_utc - timedelta(hours=1),
        )
        stale_legacy = models.Trip(
            user_id=self.passenger.id,
            role="passenger",
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date=None,
            status="active",
            seats=1,
            seats_taken=0,
            created_at=now_utc - timedelta(hours=5),
        )
        stale_dated = models.Trip(
            user_id=self.passenger.id,
            role="passenger",
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date=yesterday,
            status="active",
            seats=1,
            seats_taken=0,
            created_at=now_utc - timedelta(days=2),
        )
        # Non-ISO dates are invisible to _get_trip_datetime and must use created_at,
        # even when the string sorts after an ISO today string.
        stale_nonstandard_date = models.Trip(
            user_id=self.passenger.id,
            role="passenger",
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date="31-12-2026",
            status="active",
            seats=1,
            seats_taken=0,
            created_at=now_utc - timedelta(hours=5),
        )
        recent_nonstandard_date = models.Trip(
            user_id=self.passenger.id,
            role="passenger",
            origin="Ала-Арча",
            destination="ЦУМ",
            time="08:15",
            date="2027/01/01",
            status="active",
            seats=1,
            seats_taken=0,
            created_at=now_utc - timedelta(hours=1),
        )
        all_trips = future_trips + [
            future_passenger,
            recent_legacy,
            stale_legacy,
            stale_dated,
            stale_nonstandard_date,
            recent_nonstandard_date,
        ]
        self.db.add_all(all_trips)
        self.db.commit()
        for trip in all_trips:
            self.db.refresh(trip)

        future_ids = {trip.id for trip in future_trips} | {future_passenger.id}
        recent_ids = {recent_legacy.id, recent_nonstandard_date.id}
        stale_ids = {stale_legacy.id, stale_dated.id, stale_nonstandard_date.id}
        self.db.expunge_all()

        loaded_ids: set[int] = set()

        def _on_trip_load(target, *_args):
            loaded_ids.add(target.id)

        event.listen(models.Trip, "load", _on_trip_load)
        try:
            stats = main.cleanup_stale_trips(self.db)
        finally:
            event.remove(models.Trip, "load", _on_trip_load)

        self.assertTrue(future_ids.isdisjoint(loaded_ids))
        self.assertTrue(recent_ids.isdisjoint(loaded_ids))
        self.assertTrue(stale_ids.issubset(loaded_ids))
        self.assertEqual(stats["cancelled_passenger_trips"], 3)

        with database.SessionLocal() as check_db:
            self.assertEqual(
                check_db.query(models.Trip)
                .filter(models.Trip.id.in_(future_ids), models.Trip.status == "scheduled")
                .count(),
                len(future_ids),
            )
            for trip_id in recent_ids:
                self.assertEqual(check_db.get(models.Trip, trip_id).status, "active")
            for trip_id in stale_ids:
                self.assertEqual(check_db.get(models.Trip, trip_id).status, "cancelled")

    def test_cleanup_stale_trips_cancels_stale_passenger_search(self):
        yesterday = (datetime.strptime(self.today, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
        passenger_trip = self._trip(self.passenger, role="passenger", trip_date=yesterday, status="active")

        stats = main.cleanup_stale_trips(self.db)
        self.db.refresh(passenger_trip)

        self.assertEqual(passenger_trip.status, "cancelled")
        self.assertEqual(stats["cancelled_passenger_trips"], 1)

    def test_completed_trip_cannot_be_rolled_back_and_scheduled_cannot_be_passenger_completed(self):
        scheduled_trip = self._trip(self.driver, trip_date=self.tomorrow, status="scheduled", seats=2)
        p_trip = self._trip(self.passenger, role="passenger", trip_date=self.tomorrow, status="scheduled")
        self._request(scheduled_trip, self.passenger, requester_trip=p_trip, status="accepted")

        with self.assertRaises(HTTPException) as ctx:
            with self._route_db() as route_db:
                asyncio.run(update_trip_status(
                    scheduled_trip.id,
                    schemas.TripStatusUpdate(status="completed"),
                    current_user=self.passenger,
                    db=route_db,
                ))
        self.assertEqual(ctx.exception.status_code, 409)

        active_trip = self._trip(self.driver, trip_date=self.today, status="active", seats=2)
        with self._route_db() as route_db:
            asyncio.run(update_trip_status(
                active_trip.id,
                schemas.TripStatusUpdate(status="completed"),
                current_user=self.driver,
                db=route_db,
            ))
        with self.assertRaises(HTTPException) as ctx2:
            with self._route_db() as route_db:
                asyncio.run(update_trip_status(
                    active_trip.id,
                    schemas.TripStatusUpdate(status="active"),
                    current_user=self.driver,
                    db=route_db,
                ))
        self.assertEqual(ctx2.exception.status_code, 409)

    def test_passenger_cannot_hard_delete_paired_trip_during_in_progress_ride(self):
        trip = self._trip(self.driver, trip_date=self.today, status="in_progress", seats=2, seats_taken=1)
        p_trip = self._trip(self.passenger, role="passenger", trip_date=self.today, status="matched")
        self._request(trip, self.passenger, requester_trip=p_trip, status="accepted")

        with self.assertRaises(HTTPException) as ctx:
            with self._route_db() as route_db:
                asyncio.run(cancel_trip(p_trip.id, current_user=self.passenger, db=route_db))
        self.assertEqual(ctx.exception.status_code, 409)

    def test_cleanup_stale_trips_schedules_next_occurrence_for_recurring_trip(self):
        yesterday = (datetime.strptime(self.today, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
        trip = self._trip(self.driver, trip_date=yesterday, status="active", seats=2, seats_taken=1)
        trip.recurrence_days = "0,1,2,3,4,5,6"
        self.db.commit()
        self._request(trip, self.passenger, status="accepted")

        stats = main.cleanup_stale_trips(self.db)
        self.assertEqual(stats["completed_driver_trips"], 1)
        next_trips = (
            self.db.query(models.Trip)
            .filter(
                models.Trip.user_id == self.driver.id,
                models.Trip.id != trip.id,
                models.Trip.status == "scheduled",
            )
            .all()
        )
        self.assertEqual(len(next_trips), 1)

    def test_verify_sms_code_is_one_time_and_blocks_after_five_failures(self):
        phone = "+996555000098"
        auth.save_sms_code(phone, "654321", self.db)
        for _ in range(4):
            self.assertFalse(auth.verify_sms_code(phone, "000000", self.db))
        self.assertFalse(auth.verify_sms_code(phone, "000000", self.db))
        self.assertFalse(auth.verify_sms_code(phone, "654321", self.db))

        phone2 = "+996555000097"
        ok, _ = auth.save_sms_code(phone2, "112233", self.db)
        self.assertTrue(ok)
        self.assertTrue(auth.verify_sms_code(phone2, "112233", self.db))
        self.assertFalse(auth.verify_sms_code(phone2, "112233", self.db))

    def test_ws_connection_revoked_when_passenger_loses_trip_membership(self):
        from routers.chat import _connection_revoked

        trip = self._trip(self.driver, trip_date=self.today, status="active", seats=2, seats_taken=1)
        req = self._request(trip, self.passenger, status="accepted")
        ticket_version = int(self.passenger.token_version or 0)
        self.assertIsNone(_connection_revoked(trip.id, self.passenger.id, ticket_version))
        req.status = "cancelled"
        self.db.commit()
        self.assertEqual(
            _connection_revoked(trip.id, self.passenger.id, ticket_version),
            "Access denied to this trip chat",
        )


if __name__ == "__main__":
    unittest.main()
