from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import get_public_agent
from app.core.config import get_settings
from app.schemas.recommendation import AskRequest, AskResponse

router = APIRouter(prefix="/api/v1", tags=["Citizen Services"])


@router.post(
    "/public-chat",
    response_model=AskResponse,
    summary="Citizen AI Chat",
    description=(
        "Open-access AI endpoint for citizens and patients. "
        "Uses Sarvam 105B with emergency guidance and PHC finder tools. "
        "Fully isolated from district operational data."
    ),
)
def public_chat(body: AskRequest, agent=Depends(get_public_agent)):
    settings = get_settings()
    if not settings.sarvam_api_key:
        raise HTTPException(
            status_code=503,
            detail="Citizen Services are currently unavailable. SARVAM_API_KEY is not configured on the server.",
        )
    return agent.ask(body.message)
