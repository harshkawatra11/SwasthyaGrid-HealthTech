"""Prism ranks pending deliveries. No live calls."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.llm.decisions import DecisionError, decide
from app.main import app
from app.services.triage_service import TriageService, describe


def rec(rec_id: str, priority: str = "critical", **over) -> dict:
    return {
        "id": rec_id,
        "type": "replenishment",
        "status": "pending",
        "priority": priority,
        "confidence": 82,
        "medicine_name": "ORS",
        "target_facility_id": "kota_phc_4",
        "reasons": ["Projected stock-out in 2 days", "ORS is an emergency medicine", "Rain forecast"],
        "eta_minutes": 25,
        **over,
    }


class FakePrism:
    """Favours the order it is given, so averaging both orders can be checked."""

    def __init__(self, weights: dict[str, float], first_bonus: float = 0.0, fail: bool = False):
        self.weights, self.first_bonus, self.fail = weights, first_bonus, fail
        self.calls: list[dict] = []

    def __call__(self, settings, *, state, questions):
        self.calls.append(questions["send_first"])
        if self.fail:
            raise DecisionError(429, "busy")
        ids = list(questions["send_first"]["criteria"])
        return {
            "send_first": {
                "type": "choice",
                "probabilities": {k: self.weights[k] + (self.first_bonus if k == ids[0] else 0) for k in ids},
            }
        }


def service(prism, **over) -> TriageService:
    settings = Settings(_env_file=None, sarvam_api_key="k", **over)
    return TriageService(settings, lambda facility_id: "PHC Kota-4", ask=prism)


def test_ranks_the_top_three_and_averages_both_orders():
    prism = FakePrism({"a": 0.1, "b": 0.5, "c": 0.3, "d": 0.05}, first_bonus=0.2)
    out = service(prism).triage([rec("a"), rec("b"), rec("c", "high"), rec("d")])
    assert [i["recommendation_id"] for i in out["items"]] == ["b", "c", "a"]
    assert out["items"][2]["share"] == 0.2  # 0.1, plus half of the bonus for being listed first
    assert [i["rank"] for i in out["items"]] == [1, 2, 3]
    assert [i["above_priority"] for i in out["items"]] == [False, True, False]
    assert out["compared"] == 4
    assert [list(c["criteria"]) for c in prism.calls].count(["a", "b", "d", "c"]) == 1


def test_the_last_of_a_short_list_is_never_ranked():
    out = service(FakePrism({"a": 0.7, "b": 0.3})).triage([rec("a"), rec("b")])
    assert [i["recommendation_id"] for i in out["items"]] == ["a"]


def test_the_engines_own_verdict_is_not_shown_to_prism():
    text = describe(rec("a"), "PHC Kota-4")
    assert "PHC Kota-4" in text and "stock-out in 2 days" in text
    assert "critical" not in text and "82" not in text


def test_the_same_list_is_asked_once():
    prism = FakePrism({"a": 0.7, "b": 0.3})
    svc = service(prism)
    svc.triage([rec("a"), rec("b")])
    svc.triage([rec("b"), rec("a")])
    assert len(prism.calls) == 2  # forward and backward, one time each


def test_only_pending_stock_is_compared_up_to_the_cap():
    prism = FakePrism({"a": 0.5, "b": 0.3, "c": 0.2})
    svc = service(prism, prism_max_per_call=2)
    recs = [rec("a"), rec("b"), rec("c"), rec("x", status="approved"), rec("y", type="bed_redirect")]
    assert svc.triage(recs)["compared"] == 2
    assert set(prism.calls[0]["criteria"]) == {"a", "b"}


def test_one_delivery_needs_no_ranking():
    prism = FakePrism({"a": 1.0})
    assert service(prism).triage([rec("a")])["items"] == []
    assert prism.calls == []


def test_a_failure_gives_no_ranking_and_is_not_cached():
    prism = FakePrism({"a": 0.7, "b": 0.3}, fail=True)
    svc = service(prism)
    assert svc.triage([rec("a"), rec("b")])["items"] == []
    prism.fail = False
    assert len(svc.triage([rec("a"), rec("b")])["items"]) == 1


@pytest.mark.parametrize("query", ["", "?district_id=district_kota"])
def test_endpoint_without_a_key(query):
    res = TestClient(app).get(f"/api/v1/recommendations/triage{query}")
    assert res.status_code == 200
    assert res.json()["available"] is False and res.json()["items"] == []


def test_decide_sends_only_the_documented_fields():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content), url=str(request.url), key=request.headers["api-subscription-key"])
        return httpx.Response(200, json={"model": "sarvam-prism", "answers": {"q": {"type": "noul", "noul": 0.9}}})

    settings = Settings(_env_file=None, sarvam_api_key="k")
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        out = decide(settings, state={"a": 1}, questions={"q": {"type": "noul", "instructions": "?"}}, client=http)
    assert out["q"]["noul"] == 0.9
    assert seen.pop("url") == "https://api.sarvam.ai/v2/systemone" and seen.pop("key") == "k"
    assert set(seen) == {"model", "state", "questions"}


def test_decide_raises_on_an_error_status():
    settings = Settings(_env_file=None, sarvam_api_key="k")
    transport = httpx.MockTransport(lambda _: httpx.Response(422, text="bad key"))
    with httpx.Client(transport=transport) as http, pytest.raises(DecisionError) as exc:
        decide(settings, state={}, questions={}, client=http)
    assert exc.value.status_code == 422
