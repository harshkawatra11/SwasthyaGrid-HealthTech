from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "SwasthyaGrid AI"
    environment: str = "local"

    google_maps_api_key: str | None = None
    use_secret_manager: bool = False
    google_cloud_project: str | None = None

    # Sarvam AI: one key covers speech, chat, Prism and Document AI.
    sarvam_api_key: str | None = None
    sarvam_api_base_url: str = "https://api.sarvam.ai"

    # Chat. The conversations model answers voice turns; the reasoning model plans typed questions.
    sarvam_chat_base_url: str = "https://api.sarvam.ai/v2"
    sarvam_chat_model: str = "sarvam-105b-conversations"
    sarvam_agent_model: str = "sarvam-105b"
    sarvam_agent_reasoning_effort: str = "low"
    sarvam_fallback_model: str = "gemma4"  # hosted by Sarvam on the same endpoint and key

    # Speech. The legacy pair is used when the primary pair fails.
    sarvam_stt_model: str = "saaras:v4"
    sarvam_tts_model: str = "bulbul:v4-flash"
    sarvam_speaker: str = "simran_enhi_customer"
    sarvam_legacy_stt_model: str = "saaras:v3-realtime"
    sarvam_legacy_tts_model: str = "bulbul:v3"
    sarvam_legacy_speaker: str = "simran"
    sarvam_tts_mode: str = "ws"  # "ws" or "rest"
    voice_language: str = "auto"

    # Prism: a second opinion on pending stock recommendations.
    prism_enabled: bool = True
    sarvam_prism_model: str = "sarvam-prism"
    prism_max_per_call: int = 24
    prism_timeout_s: float = 8.0

    # Document AI: photo of a paper register page. The cap protects the account's credits.
    register_scan_enabled: bool = True
    register_scan_daily_cap: int = 60
    register_scan_max_bytes: int = 10 * 1024 * 1024

    llm_stream_with_tools: bool = True  # stream the planning call, which carries the tool list

    frontend_origins: list[str] = []  # deployed frontends; JSON list in env

    data_source: str = "auto"  # auto | seed | firestore
    firebase_service_account: str | None = None  # base64 or raw JSON
    firebase_service_account_file: str | None = None

    logistics_time_scale: float = 60.0
    logistics_scenario_start: str | None = None
    logistics_auto_pod_minutes: int = 240
    logistics_background_traffic: bool = True
    logistics_tick: bool = True
    logistics_admin_enabled: bool = True
    logistics_service_token: str | None = None
    logistics_state_path: Path = Path(__file__).resolve().parents[2] / ".runtime" / "logistics_state.json"

    seed_data_path: Path = Path(__file__).resolve().parents[2] / "data" / "seed_districts.json"

    cors_origins: list[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
    ]
    # Dev-only: lets lane worktrees on ports 3000 to 3099 reach the API.
    cors_origin_regex: str | None = r"http://(localhost|127\.0\.0\.1):30\d\d"

    @property
    def effective_cors_origin_regex(self) -> str | None:
        return None if self.environment == "production" else self.cors_origin_regex


@lru_cache
def get_settings() -> Settings:
    return Settings()
