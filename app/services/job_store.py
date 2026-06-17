"""In-memory job progress store for local long-running tasks."""

from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock
from uuid import uuid4


class JobStore:
    def __init__(self) -> None:
        self._jobs: dict[str, dict] = {}
        self._lock = Lock()

    def create(self, message: str) -> dict:
        job_id = uuid4().hex
        job = {
            "job_id": job_id,
            "status": "pending",
            "progress": 0,
            "message": message,
            "outputs": [],
            "created_at": self._now(),
            "updated_at": self._now(),
        }

        with self._lock:
            self._jobs[job_id] = job

        return job.copy()

    def get(self, job_id: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.copy() if job else None

    def update(self, job_id: str, **changes) -> dict | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            job.update(changes)
            job["updated_at"] = self._now()
            return job.copy()

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat()
