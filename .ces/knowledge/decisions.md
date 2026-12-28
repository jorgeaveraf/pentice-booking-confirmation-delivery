# Decisions

- **Explicit, approved; implementation pending:** Use one monolith, image, and default Compose service, with the UI embedded in FastAPI.
- **Explicit, planned:** Use asynchronous file-backed persistence with one owning API process; exclude databases and real delivery providers.
- **Explicit, selected for implementation:** Python 3.12, FastAPI, Pydantic 2, Uvicorn, HTTPX, pytest, uv, and Docker Compose. Final versions and commands remain **UNKNOWN**.
- **Inference:** None recorded as a project decision.

## Evidence

- `AGENTS.md`
- `docs/ARCHITECTURE.md`
- `docs/DELIVERY_PLAN.md`
