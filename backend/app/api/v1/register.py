"""Voice stock register endpoints. The spoken path uses /ws/voice in register mode;
these serve typed entries, edits, confirm and the day's history."""

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile

from app.api.deps import (
    get_llm_router,
    get_logistics_service,
    get_register_service,
    get_scan_service,
)
from app.core.config import get_settings
from app.llm.router import LlmRouter
from app.register.models import CommitRequest, CommitResult, DraftRequest, RegisterDraft
from app.register.scan import ScanService
from app.register.service import RegisterService
from app.voice.providers import SpeechChain

router = APIRouter(prefix="/register", tags=["register"])


@router.get("/status")
def status(llm: LlmRouter = Depends(get_llm_router)):
    """Which speech and language providers have keys. Empty lists mean "key not set"."""
    chain = SpeechChain(get_settings())
    return {
        "speech": [{"stt": chain.stt_label(n), "tts": chain.tts_label(n)} for n in chain.names()],
        "llm": [p.label for p in llm.providers],
        "parser": "model first, rules as fallback" if llm.configured else "rules",
        "scan": get_settings().register_scan_enabled and bool(get_settings().sarvam_api_key),
    }


@router.post("/draft", response_model=RegisterDraft)
async def draft(body: DraftRequest, service: RegisterService = Depends(get_register_service)):
    return await service.draft_from_transcript(body.facility_id, body.transcript, body.language)


@router.post("/scan", status_code=202)
async def scan(
    facility_id: str = Form(...),
    file: UploadFile = File(...),
    service: ScanService = Depends(get_scan_service),
):
    """Start reading a photo of a register page. Poll the returned job for the draft."""
    data = await file.read(get_settings().register_scan_max_bytes + 1)
    return {"job_id": await service.submit(facility_id, data)}


@router.get("/scan/{job_id}")
async def scan_result(job_id: str, service: ScanService = Depends(get_scan_service)):
    return await service.poll(job_id)


@router.post("/commit", response_model=CommitResult)
def commit(
    body: CommitRequest,
    request: Request,
    service: RegisterService = Depends(get_register_service),
):
    mirror = get_logistics_service(request) if request.query_params.get("demo_session") else None
    return service.commit(body.draft_id, body.lines, mirror=mirror)


@router.get("/history")
def history(facility_id: str | None = None, service: RegisterService = Depends(get_register_service)):
    return {"entries": service.history(facility_id)}
