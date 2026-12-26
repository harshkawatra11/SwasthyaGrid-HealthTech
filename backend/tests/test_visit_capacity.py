"""Many page loads must not lock new visitors out of the demo."""

import pytest

from app.core.exceptions import ApiError
from app.logistics import visits


@pytest.fixture(autouse=True)
def small_room(monkeypatch):
    saved = visits._visits.copy()
    visits._visits.clear()
    monkeypatch.setattr(visits, "MAX_VISITS", 3)
    yield
    visits._visits.clear()
    visits._visits.update(saved)


def key(n: int) -> str:
    return f"capacity-visit-{n:04d}"


def test_a_new_visitor_replaces_the_one_who_left_longest_ago():
    for n in range(3):
        visits.visit_world(key(n))
    visits.visit_world(key(0))  # still in use, so 1 is now the oldest
    visits.visit_world(key(3))
    assert list(visits._visits) == [key(2), key(0), key(3)]


@pytest.mark.anyio
async def test_a_visit_with_an_open_stream_is_kept():
    _, hub = visits.visit_world(key(0))
    hub.subscribe()
    for n in range(1, 5):
        visits.visit_world(key(n))
    assert key(0) in visits._visits


@pytest.mark.anyio
async def test_refuses_only_when_everyone_is_still_watching():
    for n in range(3):
        visits.visit_world(key(n))[1].subscribe()
    with pytest.raises(ApiError) as error:
        visits.visit_world(key(9))
    assert error.value.code == "demo_capacity"
