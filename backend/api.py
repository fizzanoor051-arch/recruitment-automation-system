
"""Optional REST API (FastAPI).  uvicorn backend.api:app --reload

Protected with an API key (header X-API-Key == ADMIN_PASSWORD). If ADMIN_PASSWORD is empty the API only accepts
requests from localhost clients.
"""
from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from sqlalchemy.orm import Session

from backend import models as m
from backend import repositories as repo
from backend.database import check_connection, init_db, make_session_factory
from backend.schemas import CandidateIn, CandidateOut, JobIn, MatchResult, RecruiterIn
from config.logging_config import get_logger
from config.settings import get_settings
from services.analytics import compute_metrics, load_frames
from services.job_matcher import match_candidate_to_job

log = get_logger("api")
app = FastAPI(title="Recruitment Automation API", version="1.0")
_factory = None


def get_session():
    global _factory
    if _factory is None:
        init_db()
        _factory = make_session_factory(get_settings().database_url)
    s = _factory()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def auth(request: Request, x_api_key: str | None = Header(default=None)) -> None:
    pw = get_settings().admin_password
    if pw:
        if not x_api_key or not hmac.compare_digest(x_api_key.encode(), pw.encode()):
            raise HTTPException(401, "Invalid or missing API key")
    elif request.client and request.client.host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "Set ADMIN_PASSWORD to allow remote API access")


@app.exception_handler(repo.DuplicateError)
async def _dup(_, exc):
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(repo.NotFoundError)
async def _nf(_, exc):
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.get("/health")
def health():
    ok, msg = check_connection()
    return {"ok": ok, "message": msg}


@app.get("/candidates", response_model=list[CandidateOut], dependencies=[Depends(auth)])
def list_candidates(s: Annotated[Session, Depends(get_session)]):
    return repo.list_candidates(s)


@app.post("/candidates", response_model=CandidateOut, status_code=201, dependencies=[Depends(auth)])
def create_candidate(body: CandidateIn, s: Annotated[Session, Depends(get_session)]):
    return repo.create_candidate(s, body)


@app.put("/candidates/{cid}", response_model=CandidateOut, dependencies=[Depends(auth)])
def update_candidate(
    cid: str,
    body: CandidateIn,
    s: Annotated[Session, Depends(get_session)],
):
    return repo.update_candidate(s, cid, body)


@app.delete("/candidates/{cid}", status_code=204, dependencies=[Depends(auth)])
def delete_candidate(
    cid: str,
    confirm: bool = False,
    s: Annotated[Session, Depends(get_session)] = None,
):
    try:
        repo.delete_candidate(s, cid, confirm=confirm)
    except PermissionError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/jobs", status_code=201, dependencies=[Depends(auth)])
def add_job(body: JobIn, s: Annotated[Session, Depends(get_session)]):
    job, created = repo.add_job(s, body)
    return {"id": job.id, "created": created}


@app.post("/recruiters", status_code=201, dependencies=[Depends(auth)])
def add_recruiter(body: RecruiterIn, s: Annotated[Session, Depends(get_session)]):
    return {"id": repo.create_recruiter_strict(s, body).id}


@app.get("/match", response_model=MatchResult, dependencies=[Depends(auth)])
def match(
    candidate_id: str,
    job_id: str,
    s: Annotated[Session, Depends(get_session)],
):
    job = s.get(m.JobOpportunity, job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return match_candidate_to_job(repo.get_candidate(s, candidate_id), job)


@app.get("/analytics", dependencies=[Depends(auth)])
def analytics(
    candidate_id: str | None = None,
    s: Annotated[Session, Depends(get_session)] = None,
):
    return compute_metrics(load_frames(s), candidate_id=candidate_id)
