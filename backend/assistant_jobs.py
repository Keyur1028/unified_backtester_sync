"""Bounded local background queue for Gemini workflows."""

from dataclasses import dataclass
import logging
from threading import Condition, Thread
from time import monotonic
from typing import Callable
from uuid import uuid4

from gemini_provider import describe_failure


ACTIVE = {"queued", "running", "cancelling"}
FINISHED_TTL = 20 * 60
logger = logging.getLogger(__name__)


class AssistantQueueFull(Exception):
    pass


class AssistantCancelled(Exception):
    pass


@dataclass
class Job:
    id: str
    action: Callable | None
    argument: object
    status: str = "queued"
    stage: str = "Waiting for the assistant"
    result: dict | None = None
    error: dict | None = None
    finished_at: float | None = None

    def snapshot(self):
        return {key: getattr(self, key) for key in ("id", "status", "stage", "result", "error")}


class AssistantJobs:
    def __init__(self, slots):
        self._slots = slots
        self._condition = Condition()
        self._jobs = {}
        self._worker = None

    def _prune(self):
        cutoff = monotonic() - FINISHED_TTL
        finished = sorted((job for job in self._jobs.values() if job.finished_at is not None),
                          key=lambda job: job.finished_at, reverse=True)
        for index, job in enumerate(finished):
            if index >= 24 or job.finished_at < cutoff:
                self._jobs.pop(job.id)

    def submit(self, action, argument):
        with self._condition:
            self._prune()
            if sum(job.status in ACTIVE for job in self._jobs.values()) >= 4:
                raise AssistantQueueFull()
            job = Job(uuid4().hex, action, argument)
            self._jobs[job.id] = job
            if self._worker is None:
                self._worker = Thread(target=self._work, name="gemini-assistant", daemon=True)
                self._worker.start()
            self._condition.notify()
            return job.snapshot()

    def get(self, job_id):
        with self._condition:
            self._prune()
            job = self._jobs.get(job_id)
            return job.snapshot() if job else None

    def cancel(self, job_id):
        with self._condition:
            self._prune()
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status == "queued":
                job.status = "cancelled"
                job.stage = "Cancelled"
                job.action, job.argument = None, None
                job.finished_at = monotonic()
            elif job.status == "running":
                job.status = "cancelling"
                job.stage = "Waiting for the current step to finish"
            return job.snapshot()

    def _next(self):
        with self._condition:
            while True:
                job = next((item for item in self._jobs.values() if item.status == "queued"), None)
                if job:
                    job.status = "running"
                    action, argument = job.action, job.argument
                    job.action, job.argument = None, None
                    return job, action, argument
                self._condition.wait()

    def _progress(self, job, label):
        with self._condition:
            if job.status == "cancelling":
                raise AssistantCancelled()
            job.stage = label

    def _execute(self, job, action, argument):
        result = error = None
        try:
            with self._slots:
                self._progress(job, "Starting workflow")
                result = action(argument, progress=lambda label: self._progress(job, label))
        except AssistantCancelled:
            pass
        except Exception as exc:
            failure = describe_failure(exc)
            logger.warning("Gemini workflow failed (%s, kind=%s, upstream_status=%s)",
                           type(exc).__name__, failure.kind, failure.upstream_status)
            error = {"type": failure.kind, "message": failure.message}
        with self._condition:
            if job.status == "cancelling":
                job.status, job.stage = "cancelled", "Cancelled"
            elif error:
                job.status, job.stage, job.error = "error", "Workflow failed", error
            else:
                job.status, job.stage, job.result = "success", "Complete", result
            job.finished_at = monotonic()

    def _work(self):
        while True:
            self._execute(*self._next())
