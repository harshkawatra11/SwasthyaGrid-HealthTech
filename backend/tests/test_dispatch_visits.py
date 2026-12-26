"""Fresh visits replay independently; ordinary navigation keeps the same world."""

from datetime import timedelta

from fastapi.testclient import TestClient

from app.logistics.visits import _visits, visit_world
from app.main import app


def test_visit_reuses_world_but_new_visitor_starts_fresh():
    _visits.clear()
    try:
        first, _ = visit_world("first-visitor-123456")
        start = first.now()
        first.clock.reanchor(start + timedelta(hours=12))
        again, _ = visit_world("first-visitor-123456")
        second, _ = visit_world("second-visitor-12345")
        assert again is first
        assert second is not first
        assert second.repo is not first.repo
        assert second.now() < first.now() - timedelta(hours=11)
        assert any(s.status in ("in_transit", "delayed") for s in second.active_shipments())
    finally:
        _visits.clear()


def test_dispatch_endpoints_accept_visit_and_reject_invalid_id():
    _visits.clear()
    try:
        client = TestClient(app)
        query = "?demo_session=browser-document-12345"
        assert client.get("/api/v1/logistics/clock" + query).status_code == 200
        assert client.get("/api/v1/logistics/positions" + query).status_code == 200
        assert client.get("/api/v1/logistics/clock?demo_session=bad").status_code == 400
    finally:
        _visits.clear()


def test_each_district_opens_with_multiple_distinct_moving_shipments():
    _visits.clear()
    try:
        service, _ = visit_world("dense-opening-visitor-123")
        assert service.clock.scale == 10
        for district in service.repo.districts:
            moving = [s for s in service.active_shipments()
                      if s.district_id == district["id"] and s.status in ("in_transit", "delayed")]
            assert len(moving) == 8, district["id"]
            assert len({s.destination_facility_id for s in moving}) == min(
                8, len(service.repo.facilities_in(district["id"])),
            )
            assert len({s.trip.vehicle_id for s in moving}) == len(moving)
    finally:
        _visits.clear()


def test_production_speed_controls_are_private_to_the_visit(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("LOGISTICS_ADMIN_ENABLED", "false")
    get_settings.cache_clear()
    _visits.clear()
    try:
        client = TestClient(app)
        base = "/api/v1/logistics"
        first = "?demo_session=speed-first-visitor-123"
        other = "?demo_session=speed-other-visitor-123"
        changed = client.post(base + "/admin/time-scale" + first, json={"scale": 120})
        assert changed.status_code == 200
        assert changed.json()["scale"] == 120
        assert client.get(base + "/clock" + other).json()["scale"] == 10
        assert client.post(base + "/admin/time-scale", json={"scale": 120}).status_code == 403
        assert client.post(base + "/admin/reset" + first, json={}).status_code == 200
        assert client.post(base + "/admin/reset").status_code == 403
    finally:
        _visits.clear()
        get_settings.cache_clear()


def test_no_van_is_already_carrying_what_an_officer_still_has_to_decide():
    _visits.clear()
    try:
        service, _ = visit_world("undecided-visitor-1234")
        undecided = {(r["target_facility_id"], r["medicine_name"]) for r in service.recs.list(status="pending")}
        assert ("bikaner_phc_8", "Anti-Snake Venom (ASV)") in undecided
        routine = [s for s in service.active_shipments() if s.kind == "routine"]
        carried = {(s.destination_facility_id, line.medicine_name) for s in routine for line in s.lines}
        assert routine and not carried & undecided

        rec = next(r for r in service.recs.list(status="pending") if r["target_facility_id"] == "bikaner_phc_8")
        service.recs.resolve(rec["id"], "approved", actor="Officer")
        for _ in range(12):  # two hours of ordinary traffic
            service.clock.reanchor(service.now() + timedelta(minutes=10))
            service.tick()
        same = [s for s in service.state.shipments.values() if s.destination_facility_id == "bikaner_phc_8"
                and any(line.medicine_name == rec["medicine_name"] for line in s.lines)]
        assert len(same) == 1
    finally:
        _visits.clear()


def test_an_entry_and_a_delivery_show_on_every_screen_of_one_visit_only():
    _visits.clear()
    asv, centre = "Anti-Snake Venom (ASV)", "bikaner_phc_8"
    client = TestClient(app)

    def left(visit: str) -> int:
        rows = client.get(f"/api/v1/facilities/{centre}?demo_session={visit}").json()["medicine_stock"]
        return next(m["units_remaining"] for m in rows if m["medicine_name"] == asv)

    mine, other = "screens-visitor-00001", "screens-visitor-00002"
    query = f"?demo_session={mine}"
    try:
        assert left(mine) == left(other) == 3
        draft = client.post(
            "/api/v1/register/draft" + query, json={"facility_id": centre, "transcript": "ASV 2 vial issued"}
        ).json()
        saved = client.post("/api/v1/register/commit" + query, json={"draft_id": draft["draft_id"]}).json()
        assert (saved["lines"][0]["before"], saved["lines"][0]["after"]) == (3, 1)
        assert (left(mine), left(other)) == (1, 3)
        assert len(client.get("/api/v1/register/history" + query).json()["entries"]) == 1
        assert client.get(f"/api/v1/register/history?demo_session={other}").json()["entries"] == []

        recs = client.get("/api/v1/recommendations" + query + "&status=pending").json()["recommendations"]
        rec = next(r for r in recs if r["target_facility_id"] == centre and r["subject"] == asv)
        assert "1 lyophilised vial left" in rec["reasons"][0]
        shipment = client.post(f"/api/v1/recommendations/{rec['id']}/approve" + query).json()["shipment"]
        service, _ = visit_world(mine)
        for _ in range(40):  # ten minutes at a time, until the van is at the door
            if service.derived_status(service.state.shipments[shipment["id"]]) == "arrived":
                break
            service.clock.reanchor(service.now() + timedelta(minutes=10))
            service.tick()
        service.confirm_pod(
            shipment_id=shipment["id"], pod_id="pod-1", facility_id=centre, confirmed_by="Test nurse",
            received=[{"medicine_name": x["medicine_name"], "units": x["units"]} for x in shipment["lines"]],
        )
        assert left(mine) == 1 + rec["quantity"]
        assert left(other) == 3
    finally:
        _visits.clear()
