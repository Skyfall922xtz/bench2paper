"""FastAPI transport for uploads, event replay, and per-job artifacts."""

import asyncio
import hashlib
import json
import os
import re
import shutil
import unicodedata
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp
from typing import Annotated, Any
from uuid import uuid4

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse

from contracts import TEMPLATES
from demo.fixtures import DEMO_NAMES
from pipeline.bundle import ARCHIVE_SCHEMA_VERSION
from pipeline.p2_boundary import P2Stages

from .cache import Cache, Input, artifact_file, artifact_names
from .jobs import Job, JobQueue

MAX_FILES = 8
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_UPLOAD_BYTES = 80 * 1024 * 1024
CHUNK_BYTES = 1024 * 1024
INVALID_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
RESERVED_STEMS = {
    "CON", "PRN", "AUX", "NUL", *(f"{prefix}{digit}" for prefix in ("COM", "LPT") for digit in "123456789¹²³"),
}


@dataclass(frozen=True, slots=True)
class Settings:
    data_dir: Path
    runner: str = "pipeline.run:run_pipeline"
    revision: str = "7"
    demo_mode: bool = False

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            Path(os.environ.get("BENCH2PAPER_DATA_DIR", ".bench2paper")),
            os.environ.get("BENCH2PAPER_RUNNER") or "pipeline.run:run_pipeline",
            os.environ.get("BENCH2PAPER_RUNNER_REVISION") or "7",
            os.environ.get("DEMO_MODE") == "1",
        )

    @property
    def fixtures(self) -> Path:
        return self.data_dir / "fixtures"


def normalized_name(filename: str | None) -> str:
    name = unicodedata.normalize("NFC", filename or "")
    if (
        not name or name.strip() != name or name.endswith(".") or len(name.encode("utf-8")) > 200
        or INVALID_NAME.search(name) or name.split(".", 1)[0].upper() in RESERVED_STEMS
    ):
        raise HTTPException(422, "Every file must have a valid, portable filename.")
    return name


def parse_config(value: str) -> dict[str, Any]:
    if len(value) > 16_384:
        raise HTTPException(422, "Job configuration is too large.")
    try:
        config = json.loads(value)
        if isinstance(config, dict):
            json.dumps(config, ensure_ascii=False, allow_nan=False).encode("utf-8")
            return config
    except (ValueError, RecursionError):
        pass
    raise HTTPException(422, "Job configuration must be a JSON object with finite values.")


async def save_uploads(files: list[UploadFile], destination: Path) -> list[Input]:
    inputs: list[Input] = []
    total = 0
    names: set[str] = set()
    for upload in files:
        name = normalized_name(upload.filename)
        if name.casefold() in names:
            raise HTTPException(422, "Upload files with distinct names.")
        names.add(name.casefold())
        path = destination / name
        digest = hashlib.sha256()
        size = 0
        with path.open("xb") as output:
            while chunk := await upload.read(CHUNK_BYTES):
                size += len(chunk)
                total += len(chunk)
                if size > MAX_FILE_BYTES or total > MAX_UPLOAD_BYTES:
                    raise HTTPException(413, "The upload exceeds the 32 MiB per-file or 80 MiB total limit.")
                digest.update(chunk)
                output.write(chunk)
        if size == 0:
            raise HTTPException(422, f"{name} is empty.")
        inputs.append(Input(name, path, digest.hexdigest()))
    return inputs


async def stream_job(job: Job, after: int) -> AsyncIterator[str]:
    index = min(after, len(job.events))
    yield "retry: 1000\n\n"
    while True:
        job.changed.clear()
        while index < len(job.events):
            event = job.events[index]
            index += 1
            yield f"id: {index}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
        if job.finished:
            yield f"event: done\ndata: {json.dumps({'status': job.status, 'source': job.source})}\n\n"
            return
        try:
            async with asyncio.timeout(15):
                await job.changed.wait()
        except TimeoutError:
            yield ": keep-alive\n\n"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    uploads = settings.data_dir / "uploads"
    cache_dir = settings.data_dir / "cache"

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        uploads.mkdir(parents=True, exist_ok=True)
        cache_dir.mkdir(parents=True, exist_ok=True)
        revision = f"{settings.runner}@{settings.revision}"
        if settings.runner == "pipeline.run:run_pipeline":
            p2 = P2Stages.from_env()
            synthesis = "llm" if os.environ.get("BENCH2PAPER_ENABLE_SYNTH_LLM") == "1" else "structural"
            revision = f"{revision}:archive-{ARCHIVE_SCHEMA_VERSION}:{p2.design_reference}:{p2.stats_reference}:{synthesis}"
        application.state.jobs = JobQueue(Cache(cache_dir), settings.runner, revision, settings.demo_mode)
        try:
            yield
        finally:
            await application.state.jobs.close()

    app = FastAPI(title="bench2paper", lifespan=lifespan)

    def get_job(request: Request, job_id: str) -> Job:
        job = request.app.state.jobs.jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "This job is no longer available.")
        return job

    @app.get("/health")
    async def health():
        return {"status": "ok", "demo_mode": settings.demo_mode}

    @app.get("/demo-files")
    async def demo_files(request: Request):
        if any(not (settings.fixtures / name).is_file() for name in DEMO_NAMES):
            raise HTTPException(503, "The example files are incomplete. Prepare the demo fixtures and try again.")
        return {
            "files": [
                {"name": name, "url": request.url_for("demo_file", name=name).path}
                for name in DEMO_NAMES
            ]
        }

    @app.get("/demo-files/{name}")
    async def demo_file(name: str):
        if name not in DEMO_NAMES or not (settings.fixtures / name).is_file():
            raise HTTPException(404, "This demo file is unavailable.")
        return FileResponse(settings.fixtures / name, filename=name)

    @app.post("/jobs", status_code=202)
    async def submit_job(
        request: Request,
        files: Annotated[list[UploadFile], File()],
        template: Annotated[str, Form()] = "nature",
        config: Annotated[str, Form()] = "{}",
    ):
        if template not in TEMPLATES:
            raise HTTPException(422, "Select Nature, ACS, or IEEE.")
        if not 1 <= len(files) <= MAX_FILES:
            raise HTTPException(422, f"Upload between 1 and {MAX_FILES} files.")
        parsed = parse_config(config)
        upload_dir = Path(mkdtemp(prefix="job-", dir=uploads))
        transferred = False
        try:
            inputs = await save_uploads(files, upload_dir)
            job = Job(uuid4().hex, template)
            transferred = request.app.state.jobs.submit(job, inputs, parsed, upload_dir)
            if not transferred:
                raise HTTPException(503, "The analysis queue is full. Try again in a moment.", headers={"Retry-After": "5"})
            return job.snapshot()
        finally:
            if not transferred:
                shutil.rmtree(upload_dir, ignore_errors=True)

    @app.get("/jobs/{job_id}")
    async def job_snapshot(request: Request, job_id: str):
        return get_job(request, job_id).snapshot()

    @app.get("/jobs/{job_id}/events")
    async def job_events(
        request: Request,
        job_id: str,
        last_event_id: Annotated[int, Header(ge=0)] = 0,
    ):
        job = get_job(request, job_id)
        return StreamingResponse(
            stream_job(job, last_event_id),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/artifacts/{job_id}/{name:path}")
    async def job_artifact(request: Request, job_id: str, name: str):
        job = get_job(request, job_id)
        if job.artifacts is None or job.result is None or name not in artifact_names(job.result):
            raise HTTPException(404, "This artifact is unavailable.")
        path = artifact_file(job.artifacts, name)
        if path is None:
            raise HTTPException(404, "This artifact is unavailable.")
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'",
        }
        disposition = "inline" if path.suffix.lower() in (".png", ".svg", ".pdf") else "attachment"
        return FileResponse(path, filename=path.name, content_disposition_type=disposition, headers=headers)

    return app


app = create_app()
