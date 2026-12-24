# 05 — AI Engine

## Separation of Concerns
- **Prediction** (numbers) → Forecast Engine (statistical/ML, see [06-forecasting.md](06-forecasting.md)). Deterministic, auditable.
- **Optimization** (what to move where) → Optimization/Recommendation Engine (see [07-recommendation-engine.md](07-recommendation-engine.md)). Rule + heuristic based.
- **Explanation** (why, in plain language) → Sarvam 105B. **The model never generates the prediction numbers** — it explains numbers already computed deterministically, which keeps the system auditable and avoids hallucinated statistics.

## "Ask SwasthyaGrid"
A tool-calling loop (`app/agents/tool_loop.py`, used by `health_agent.py` and `public_agent.py`):

- Model: `sarvam-105b` with low reasoning effort, then `sarvam-105b-conversations`, then `gemma4` hosted by Sarvam. All use `SARVAM_API_KEY`.
- When a question names a district or a numbered health centre, the first call must use a tool (`names_a_place` in `app/tools/resolve.py`).
- Agent loop: user message → the model decides which tool(s) to call (`get_medicine_stock`, `get_forecast`, `get_recommendations`, `get_facility_detail`, `get_causal_chain`, ...) → tools execute against the same `services/` layer used by REST endpoints → results fed back to the model → final natural-language answer.
- Max 5 tool-call iterations, graceful fallback message if the loop doesn't converge or the API key/quota is unavailable.
- System prompt (in `app/prompts/`) tells the model to: only reference data returned by tools (no fabrication), always mention confidence when citing a forecast, and defer to "an administrator should review this" language rather than issuing directives.

## Register scanning
`app/register/scan.py` sends one photo to Sarvam Document AI with a fixed schema (medicine, received, issued, wasted). Rows are matched to the medicine catalogue and become a normal register draft. Unknown medicines and low-confidence rows are flagged. Nothing is saved until a person confirms.

## Which delivery goes first
`app/services/triage_service.py` gives Sarvam Prism the facts of every pending stock delivery, without the engine's own priority or confidence, and asks which should go first. It asks in both list orders and averages, because order sways the answer. The board shows the top three. Prism never changes a priority, a quantity or a status.

## Confidence Scoring
Every forecast/recommendation confidence score is a deterministic function of:
- Historical data volume/recency (more days of data → higher confidence)
- Forecast horizon (tomorrow > next week > next month)
- Number of corroborating factors (weather + trend + nearby outbreak agreeing → higher confidence)
- Distance/logistics feasibility for redistribution recommendations

This is computed in `services/`, not by the model — see [07-recommendation-engine.md](07-recommendation-engine.md) for the formula.

## Explainability Contract
Any UI element showing a predicted number or recommended action must render, at minimum:
1. The number/action itself
2. A confidence percentage
3. A short list of contributing factors (2–5 bullets)

This contract is enforced at the API layer (`03-api-contract.md`) so the frontend cannot render a prediction without its explanation.
