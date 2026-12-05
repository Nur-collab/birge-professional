"""Tests for AUD-031 SLI/SLO tracking, GET /admin/slo, and standalone worker.py."""
import asyncio
from pathlib import Path
import sys

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import auth  # noqa: E402
import database  # noqa: E402
import main  # noqa: E402
import models  # noqa: E402
import slo  # noqa: E402
import worker  # noqa: E402


def _reset_db():
    database.Base.metadata.drop_all(bind=database.engine)
    database.Base.metadata.create_all(bind=database.engine)
    slo.reset_slo_metrics()


def test_slo_collector_tracks_budget_percentiles_and_excludes_probes():
    collector = slo.SloCollector(window_seconds=60.0, max_samples=100)
    collector.record("/health", 500, 1200.0)
    collector.record("/ready", 503, 900.0)
    assert collector.snapshot()["window"]["requests"] == 0
    assert collector.snapshot()["cumulative"]["probe_requests"] == 2

    for ms in (10.0, 20.0, 30.0, 40.0, 100.0):
        collector.record("/trips/matches", 200, ms)
    snap = collector.snapshot()
    assert snap["slo_status"] == "healthy"
    assert snap["window"]["requests"] == 5
    assert snap["window"]["latency_p50_ms"] == 30.0
    assert snap["window"]["latency_p95_ms"] == 100.0
    assert snap["window"]["availability_pct"] == 100.0

    # Inject 5xx errors to push availability below degraded threshold (<99.0%).
    collector.record("/trips/broken", 500, 50.0)
    degraded = collector.snapshot()
    assert degraded["slo_status"] == "breached"
    assert degraded["window"]["status_5xx"] == 1
    assert degraded["window"]["top_5xx_routes"] == [{"route": "/trips/broken", "count": 1}]


def test_admin_slo_endpoint_enforces_admin_and_reports_metrics():
    _reset_db()
    with database.SessionLocal() as db:
        regular = models.User(phone="+996555990011", name="Regular", is_verified=True)
        admin = models.User(phone="+996555000001", name="Admin", is_verified=True)
        db.add_all([regular, admin])
        db.commit()
        db.refresh(regular)
        db.refresh(admin)
        reg_token = auth.create_access_token({"sub": str(regular.id), "ver": regular.token_version})
        admin_token = auth.create_access_token({"sub": str(admin.id), "ver": admin.token_version})

    client = TestClient(main.app)
    try:
        assert client.get("/admin/slo").status_code == 401
        assert (
            client.get("/admin/slo", headers={"Authorization": f"Bearer {reg_token}"}).status_code
            == 403
        )
        # Generate a tracked request before inspecting /admin/slo.
        assert (
            client.get("/trips/matches", params={"origin": "Ош", "destination": "Ала"}).status_code
            in (200, 401, 422)
        )
        res = client.get("/admin/slo", headers={"Authorization": f"Bearer {admin_token}"})
        assert res.status_code == 200
        body = res.json()
        assert body["slo_status"] in ("healthy", "degraded", "breached")
        assert body["dependencies"]["database"] is True
        assert body["window"]["requests"] >= 1
        assert "web_background_loops_enabled" in body
    finally:
        client.close()


def test_web_background_loops_toggle_and_worker_lifecycle(monkeypatch):
    monkeypatch.setenv("WEB_BACKGROUND_LOOPS_ENABLED", "false")
    assert main.web_background_loops_enabled() is False
    tasks = asyncio.run(main.startup_tasks())
    assert tasks == []

    monkeypatch.setenv("WEB_BACKGROUND_LOOPS_ENABLED", "true")
    assert main.web_background_loops_enabled() is True

    calls = []

    def fake_cleanup():
        calls.append("cleanup")
        return {"cancelled_driver_trips": 0}

    async def idle_loop():
        calls.append("loop_start")
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            calls.append("loop_cancel")
            raise

    monkeypatch.setattr(worker, "run_cleanup_if_leader", fake_cleanup)
    monkeypatch.setattr(worker, "stale_cleanup_loop", idle_loop)
    monkeypatch.setattr(worker, "reminder_loop", idle_loop)
    monkeypatch.setattr(worker, "retention_enabled", lambda: False)

    async def _run_and_stop():
        stop_event = asyncio.Event()

        async def trigger_stop():
            await asyncio.sleep(0.05)
            stop_event.set()

        stopper = asyncio.create_task(trigger_stop())
        await worker.run_worker(stop_event=stop_event)
        await stopper

    asyncio.run(_run_and_stop())
    assert "cleanup" in calls
    assert calls.count("loop_start") == 2
    assert calls.count("loop_cancel") == 2
