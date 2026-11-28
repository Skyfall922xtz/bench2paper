"""In-memory jobs backed by an on-disk, content-addressed result cache."""

import asyncio
import importlib
import logging
import shutil
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal

from contracts import JobEvent, JobResult, STAGES, Stage, Status, to_dict

from pipeline.errors import SchemaClarificationRequired

from .cache import Cache, Entry, Input, cache_key

log = logging.getLogger(__name__)
JobStatus = Literal["queued", "running", "complete", "failed"]
Source = Literal["live", "cache", "demo"]
MAX_ACTIVE_JOBS = 8
MAX_RETAINED_JOBS = 128


@dataclass(slots=True)
class Job:
    id: str
    template: str
    status: JobStatus = "queued"
    source: Source = "live"
    result: dict[str, Any] | None = None
    error: str | None = None
    issue: dict[str, str] | None = None
    artifacts: Path | None = None
    events: list[dict[str, Any]] = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def finished(self) -> bool:
        return self.status in ("complete", "failed")

    def snapshot(self) -> dict[str, Any]:
        return {
            "job_id": self.id, "status": self.status, "source": self.source,
            "template": self.template, "result": self.result, "error": self.error,
            "events": self.events, **({"issue": self.issue} if self.issue else {}),
        }

    def record(self, event: dict[str, Any]) -> None:
        self.events.append({"job_id": self.id, **event})
        self.changed.set()

    def replay(self, entry: Entry, source: Source) -> None:
        self.source = source
        self.result = entry.result
        self.artifacts = entry.artifacts
        for event in entry.events:
            self.record(event)
        self.status = "complete"
        self.changed.set()


class JobQueue:
    def __init__(self, cache: Cache, runner: str, revision: str, demo_mode: bool):
        self.cache = cache
        self.runner = runner
        self.revision = revision
        self.demo_mode = demo_mode
        self.jobs: OrderedDict[str, Job] = OrderedDict()
        self.tasks: set[asyncio.Task[None]] = set()
        self.workers = asyncio.Semaphore(2)
        self.key_locks = [asyncio.Lock() for _ in range(64)]

    def submit(self, job: Job, inputs: list[Input], config: dict[str, Any], upload_dir: Path) -> bool:
        if len(self.tasks) >= MAX_ACTIVE_JOBS:
            return False
        if len(self.jobs) >= MAX_RETAINED_JOBS:
            finished = next(job_id for job_id, previous in self.jobs.items() if previous.finished)
            del self.jobs[finished]
        self.jobs[job.id] = job
        task = asyncio.create_task(self.execute(job, inputs, config, upload_dir))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return True

    async def close(self) -> None:
        await asyncio.gather(*self.tasks, return_exceptions=True)

    async def execute(self, job: Job, inputs: list[Input], config: dict[str, Any], upload_dir: Path) -> None:
        try:
            key = cache_key(inputs, config, job.template, self.revision)
            lock = self.key_locks[int(key[:2], 16) % len(self.key_locks)]
            async with lock:
                cached = await asyncio.to_thread(self.cache.read, key)
                if cached is not None:
                    job.replay(cached, "demo" if self.demo_mode else "cache")
                    return
                if self.demo_mode:
                    raise ValueError("This run is not prewarmed. Use the demo files and a prewarmed journal template.")
                async with self.workers:
                    job.status = "running"
                    loop = asyncio.get_running_loop()
                    entry = await asyncio.to_thread(self.run, job, inputs, config, key, loop)
                    job.result = entry.result
                    job.artifacts = entry.artifacts
                    job.status = "complete"
        except SchemaClarificationRequired as exc:
            job.issue = {"kind": "schema_clarification", "file": exc.filename, "column": exc.column}
            self.fail(job, str(exc))
        except ValueError as exc:
            self.fail(job, str(exc))
        except Exception:
            log.exception("Pipeline failed for job %s", job.id)
            self.fail(job, "The analysis could not finish. Check the server log or try another file.")
        finally:
            job.changed.set()
            await asyncio.to_thread(shutil.rmtree, upload_dir, ignore_errors=True)

    @staticmethod
    def fail(job: Job, message: str) -> None:
        stage = job.events[-1]["stage"] if job.events else STAGES[0]
        job.record({"stage": stage, "status": "failed", "msg": message, "confidence": None})
        job.status = "failed"
        job.error = message

    def run(
        self, job: Job, inputs: list[Input], config: dict[str, Any], key: str, loop: asyncio.AbstractEventLoop,
    ) -> Entry:
        events: list[dict[str, Any]] = []

        def emit(stage: Stage, status: Status, msg: str, confidence: float | None = None) -> None:
            event = asdict(JobEvent(job.id, stage, status, msg, confidence))
            del event["job_id"]
            events.append(event)
            loop.call_soon_threadsafe(job.record, event)

        module, function = self.runner.split(":", maxsplit=1)
        run_pipeline = getattr(importlib.import_module(module), function)
        with TemporaryDirectory(prefix=".build-", dir=self.cache.directory) as temporary:
            staging = Path(temporary)
            artifacts = staging / "artifacts"
            artifacts.mkdir()
            paths = [item.path for item in sorted(inputs, key=lambda item: item.name)]
            result = run_pipeline(paths, config, job.template, artifacts, emit)
            if not isinstance(result, JobResult):
                raise TypeError("Configured runner must return a canonical JobResult.")
            return self.cache.publish(staging, key, to_dict(result), events)
