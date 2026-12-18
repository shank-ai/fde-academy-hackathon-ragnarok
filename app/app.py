"""RAGnarök LaneSure claims assistant — POST /ask service.

Run from the repository folder:
    pip install -r app/requirements.txt
    cp app/.env.example app/.env  # add your free API key(s) / LLM_CHAIN
    python app/app.py

The assistant answers only from LaneSure's documents and read-only claims
database, cites clauses, masks role-restricted data, and declines what it must.
"""
import os

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

# Read app/.env if it exists. Environment variables already set win (e.g. DATA_DIR).
_ENV = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_ENV):
    for _line in open(_ENV, encoding="utf-8-sig"):
        _key, _eq, _val = _line.strip().partition("=")
        if _eq and not _key.startswith("#") and _val.strip():
            os.environ.setdefault(_key.strip(), _val.strip().strip('"').strip("'"))

from rag.answer import Assistant  # noqa: E402
from rag.ui import INDEX_HTML  # noqa: E402

ASSISTANT = Assistant()
app = FastAPI(title="LaneSure Claims Assistant (RAGnarök)")


class User(BaseModel):
    id: str
    role: str


class Ask(BaseModel):
    question: str
    user: User
    conversation_id: str | None = None


@app.get("/", response_class=HTMLResponse)
def index():
    return INDEX_HTML


@app.get("/health")
def health():
    return {
        "status": "ok",
        "chunks": len(ASSISTANT.store.chunks),
        "indexed_sources": len({c.source for c in ASSISTANT.store.chunks}),
        "ingestion_issues": len(ASSISTANT.store.log),
    }


@app.post("/ask")
def ask(req: Ask):
    return ASSISTANT.ask(req.question, req.user.model_dump(), req.conversation_id)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", 8000)))
