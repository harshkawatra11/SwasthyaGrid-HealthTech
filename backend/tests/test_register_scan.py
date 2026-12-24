"""Page scanning: row matching, the Document AI job, limits, and that nothing is written early."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import deps
from app.core.config import Settings
from app.core.exceptions import ApiError
from app.logistics.catalog import medicines
from app.main import app
from app.register.scan import SOURCE, ScanService, _units, match_medicine, to_lines
from app.register.service import RegisterService

KOTA = "kota_phc_4"
ASV = "Anti-Snake Venom (ASV)"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

RESULTS = {
    "result": {"rows": [{"medicine_name": "ORS", "received": "40", "issued": 25, "wasted": ""}]},
    "annotations": {"rows": [{"received": {"confidence": 0.98}, "issued": {"confidence": 0.95}}]},
}


class FakeDocAi:
    """Answers the three Document AI calls and remembers each request."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.states = ["completed"]
        self.submit_status = 201
        self.status_code = 200
        self.results_code = 200
        self.results = RESULTS
        self.error: type[httpx.HTTPError] | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error("boom", request=request)
        path = request.url.path
        if path.endswith("/extract"):
            return httpx.Response(self.submit_status, json={"job_id": "job-1"})
        if path.endswith("/status"):
            state = self.states.pop(0) if len(self.states) > 1 else self.states[0]
            return httpx.Response(self.status_code, json={"status": state})
        return httpx.Response(self.results_code, json=self.results)


@pytest.fixture
def register() -> RegisterService:
    svc = deps.get_register_service()
    svc._logistics().reset()
    return svc


@pytest.fixture
def api() -> FakeDocAi:
    return FakeDocAi()


def _scanner(register: RegisterService, api: FakeDocAi, **overrides) -> ScanService:
    settings = Settings(_env_file=None, **{"sarvam_api_key": "test-key", **overrides})
    return ScanService(settings, register, transport=httpx.MockTransport(api))


@pytest.mark.parametrize(
    ("written", "name"),
    [
        ("Paracetamol 500mg", "Paracetamol"),
        ("पेरासिटामोल", "Paracetamol"),
        ("ASV", ASV),
        ("Amlodipin 5mg", "Amlodipine 5 mg"),
        ("Azithromycin", None),
        ("BCG vaccine", None),
        ("Paracetmol", "Paracetamol"),
        ("", None),
    ],
)
def test_match_medicine(written, name):
    assert match_medicine(written, list(medicines())) == name


def test_to_lines_reads_numbers_and_flags_doubtful_rows():
    lines = to_lines(
        {
            "result": {
                "rows": [
                    {"medicine_name": "ORS", "received": "40", "issued": "", "wasted": None},
                    {"medicine_name": "Paracetamol", "received": 120, "issued": "30", "wasted": "x"},
                    {"medicine_name": "Azithromycin", "received": 5},
                    {"medicine_name": "", "received": 0},
                ]
            },
            "annotations": {
                "rows": [
                    {"received": {"confidence": 0.99}},
                    {"received": {"confidence": 0.99}, "issued": {"confidence": 0.4}},
                ]
            },
        }
    )
    ors, paracetamol, unknown = lines
    assert (ors.received, ors.issued, ors.wasted, ors.note) == (40, 0, 0, None)
    assert (paracetamol.received, paracetamol.issued, paracetamol.wasted) == (120, 30, 0)
    assert paracetamol.confidence == 0.4
    assert paracetamol.note == "hard to read, check against the page"
    assert unknown.medicine_name is None
    assert unknown.raw_span == "Azithromycin"
    assert unknown.note == "not in catalogue: Azithromycin"


@pytest.mark.anyio
async def test_submit_then_poll_until_ready(register, api):
    scanner = _scanner(register, api)
    api.states = ["processing", "completed"]
    job = await scanner.submit(KOTA, JPEG)
    assert await scanner.poll(job) == {"status": "processing", "draft": None}
    ready = await scanner.poll(job)
    assert ready["status"] == "ready"
    assert ready["draft"].parser == SOURCE == "scan:Sarvam Document AI"
    assert ready["draft"].transcript == "Register page, 1 rows"
    calls = len(api.requests)
    again = await scanner.poll(job)
    assert again["draft"].draft_id == ready["draft"].draft_id
    assert len(api.requests) == calls


@pytest.mark.anyio
async def test_nothing_is_written_before_commit(register, api):
    def units() -> int:
        return int(register._balances(KOTA).get("ORS", {}).get("units_remaining", 0))

    scanner = _scanner(register, api)
    before = units()
    draft = (await scanner.poll(await scanner.submit(KOTA, PNG)))["draft"]
    assert units() == before
    assert register.history(KOTA) == []
    register.commit(draft.draft_id)
    assert units() == before + 15


@pytest.mark.anyio
async def test_outgoing_form(register, api):
    await _scanner(register, api).submit(KOTA, PNG)
    (request,) = api.requests
    assert request.url.path == "/doc-ai/v1/job/extract"
    assert request.headers["api-subscription-key"] == "test-key"
    body = request.read()
    for field in ("schema", "language", "mode", "output_format", "instructions", "file"):
        assert f'name="{field}"'.encode() in body
    assert b'name="model"' not in body
    assert b'filename="register.png"' in body


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("data", "overrides", "status"),
    [
        (b"%PDF-1.7 page", {}, 415),
        (JPEG, {"register_scan_max_bytes": 16}, 413),
        (JPEG, {"sarvam_api_key": None}, 503),
        (JPEG, {"register_scan_enabled": False}, 503),
    ],
)
async def test_refused_uploads_make_no_call(register, api, data, overrides, status):
    with pytest.raises(ApiError) as err:
        await _scanner(register, api, **overrides).submit(KOTA, data)
    assert err.value.status_code == status
    assert api.requests == []


@pytest.mark.anyio
async def test_the_61st_scan_of_the_day_is_refused(register, api):
    scanner = _scanner(register, api)
    for _ in range(60):
        await scanner.submit(KOTA, JPEG)
    with pytest.raises(ApiError) as err:
        await scanner.submit(KOTA, JPEG)
    assert (err.value.status_code, err.value.code) == (429, "scan_limit")
    assert len(api.requests) == 60


@pytest.mark.anyio
async def test_unknown_job(register, api):
    with pytest.raises(ApiError) as err:
        await _scanner(register, api).poll("nope")
    assert err.value.status_code == 404
    assert api.requests == []


@pytest.mark.anyio
@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ReadTimeout])
async def test_submit_transport_error(register, api, error):
    api.error = error
    with pytest.raises(ApiError) as err:
        await _scanner(register, api).submit(KOTA, JPEG)
    assert (err.value.status_code, err.value.code) == (502, "scan_failed")


@pytest.mark.anyio
async def test_submit_refused_by_document_ai(register, api):
    api.submit_status = 403
    with pytest.raises(ApiError) as err:
        await _scanner(register, api).submit(KOTA, JPEG)
    assert (err.value.status_code, err.value.code) == (502, "scan_failed")


@pytest.mark.anyio
async def test_poll_recovers_from_transient_failures(register, api):
    scanner = _scanner(register, api)
    job = await scanner.submit(KOTA, JPEG)
    waiting = {"status": "processing", "draft": None}
    api.error = httpx.ConnectError
    assert await scanner.poll(job) == waiting
    api.error = None
    for code in (429, 503):
        api.status_code = code
        assert await scanner.poll(job) == waiting
    api.status_code = 200
    for code in (409, 429, 500):
        api.results_code = code
        assert await scanner.poll(job) == waiting
    api.results_code = 200
    assert (await scanner.poll(job))["status"] == "ready"


@pytest.mark.anyio
@pytest.mark.parametrize("field", ["status_code", "results_code"])
async def test_poll_unexpected_client_error(register, api, field):
    scanner = _scanner(register, api)
    job = await scanner.submit(KOTA, JPEG)
    setattr(api, field, 403)
    with pytest.raises(ApiError) as err:
        await scanner.poll(job)
    assert (err.value.status_code, err.value.code) == (502, "scan_failed")


@pytest.mark.anyio
async def test_failed_job_and_empty_page(register, api):
    scanner = _scanner(register, api)
    job = await scanner.submit(KOTA, JPEG)
    api.results = {"result": {"rows": []}}
    with pytest.raises(ApiError) as err:
        await scanner.poll(job)
    assert (err.value.status_code, err.value.code) == (422, "scan_empty")
    api.states = ["failed"]
    with pytest.raises(ApiError) as err:
        await scanner.poll(job)
    assert (err.value.status_code, err.value.code) == (422, "scan_unreadable")
    with pytest.raises(ApiError) as err:
        await scanner.poll(job)
    assert err.value.status_code == 404


def test_endpoints(register, api):
    scanner = _scanner(register, api)
    app.dependency_overrides[deps.get_scan_service] = lambda: scanner
    try:
        client = TestClient(app)
        started = client.post(
            "/api/v1/register/scan",
            data={"facility_id": KOTA},
            files={"file": ("IMG_from_phone.jpg", JPEG, "image/jpeg")},
        )
        assert started.status_code == 202
        assert b"IMG_from_phone" not in api.requests[0].read()
        ready = client.get(f"/api/v1/register/scan/{started.json()['job_id']}").json()
        assert ready["status"] == "ready"
        assert ready["draft"]["parser"] == SOURCE
        refused = client.post(
            "/api/v1/register/scan", data={"facility_id": KOTA}, files={"file": ("a.pdf", b"%PDF", "image/jpeg")}
        )
        assert (refused.status_code, refused.json()["code"]) == (415, "scan_type")
        assert client.get("/api/v1/register/status").json()["scan"] is False  # no key in tests
    finally:
        app.dependency_overrides.pop(deps.get_scan_service, None)


def test_units_reads_a_thousands_comma():
    assert _units("1,200") == 1200
    assert _units("") == 0


@pytest.mark.parametrize(
    "written, name",
    [
        ("एंटी स्नेक वेनम", "Anti-Snake Venom (ASV)"),
        ("Anti venom", "Anti-Snake Venom (ASV)"),
        ("एंटी रेबीज वैक्सीन", "Anti-Rabies Vaccine (ARV)"),
        ("टिटनेस", "Tetanus Toxoid (TT)"),
    ],
)
def test_hindi_and_short_names_match(written, name):
    assert match_medicine(written, list(medicines())) == name
