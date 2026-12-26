"""HTTP service for n8n. Every address except /health needs the header X-API-Key."""
import hmac
import os

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import db, pipeline

app = FastAPI(title="Company Performance and Risk Reporting", docs_url=None, redoc_url=None, openapi_url=None)


def need_key(x_api_key: str = Header(default="")):
    expected = os.getenv("REPORT_API_KEY", "")
    if not expected:
        raise HTTPException(503, "REPORT_API_KEY is not set on the server")
    if not hmac.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(401, "Wrong or missing API key")


class RunRequest(BaseModel):
    month: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    download: bool = True


class Decision(BaseModel):
    approve: bool
    person: str = Field(min_length=1, max_length=100)
    note: str | None = Field(default=None, max_length=500)


@app.get("/health")
def health():
    try:
        db.query("SELECT 1 AS ok")
    except Exception:
        raise HTTPException(503, "Database is not reachable")
    return {"status": "ok"}


@app.post("/runs", dependencies=[Depends(need_key)])
def start_run(request: RunRequest):
    """Waits until the run is finished (about one minute) and returns its result."""
    try:
        return pipeline.run(request.month, download=request.download)
    except pipeline.Busy as error:
        raise HTTPException(409, str(error))
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.get("/runs/{run_id}", dependencies=[Depends(need_key)])
def get_run(run_id: int):
    result = pipeline.describe(run_id)
    if result is None:
        raise HTTPException(404, "No such run")
    return result


@app.post("/runs/{run_id}/decision", dependencies=[Depends(need_key)])
def decide(run_id: int, decision: Decision):
    try:
        return pipeline.decide(run_id, decision.approve, decision.person, decision.note)
    except LookupError as error:
        raise HTTPException(404, str(error))
    except ValueError as error:
        raise HTTPException(409, str(error))


@app.get("/runs/{run_id}/report", dependencies=[Depends(need_key)])
def report(run_id: int):
    path = pipeline.workbook_path(run_id)
    if path is None or not path.exists():
        raise HTTPException(404, "No workbook for this run")
    return FileResponse(path, filename=path.name)
