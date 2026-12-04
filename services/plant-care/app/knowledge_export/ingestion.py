import logging
import time
from collections.abc import Callable

logger = logging.getLogger(__name__)
FINISHED = frozenset({"COMPLETE", "FAILED", "STOPPED"})


class IngestionFailed(Exception):
    """The ingestion job did not complete in time or ended in a failure."""


class KnowledgeBaseIngestion:
    """Runs the data source ingestion job and waits; the base embeds only what changed."""

    def __init__(
        self,
        client,
        knowledge_base_id: str,
        data_source_id: str,
        poll_seconds: float,
        timeout_seconds: float,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self._base = knowledge_base_id
        self._source = data_source_id
        self._poll_seconds = poll_seconds
        self._timeout_seconds = timeout_seconds
        self._sleep = sleep
        self._clock = clock

    def run(self) -> dict:
        job = self._client.start_ingestion_job(
            knowledgeBaseId=self._base, dataSourceId=self._source
        )["ingestionJob"]
        job_id = job["ingestionJobId"]
        deadline = self._clock() + self._timeout_seconds
        while job["status"] not in FINISHED:
            if self._clock() >= deadline:
                raise IngestionFailed(f"job {job_id} still {job['status']} after the timeout")
            self._sleep(self._poll_seconds)
            job = self._client.get_ingestion_job(
                knowledgeBaseId=self._base, dataSourceId=self._source, ingestionJobId=job_id
            )["ingestionJob"]
        statistics = job.get("statistics", {})
        logger.info(
            "ingestion finished",
            extra={"ingestion_status": job["status"], "ingestion_statistics": statistics},
        )
        if job["status"] != "COMPLETE":
            reasons = job.get("failureReasons", [])
            raise IngestionFailed(f"job {job_id} ended as {job['status']}: {reasons}")
        return statistics
