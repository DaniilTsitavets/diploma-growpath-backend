import logging
from collections.abc import Iterable

from app.knowledge_export.documents import PREFIX
from app.knowledge_export.plan import ExportPlan

logger = logging.getLogger(__name__)
DELETE_BATCH = 1000


class DocumentBucket:
    """The S3 bucket the knowledge base reads its documents from."""

    def __init__(self, client, bucket: str) -> None:
        self._client = client
        self._bucket = bucket

    def stored_etags(self) -> dict[str, str]:
        etags: dict[str, str] = {}
        pages = self._client.get_paginator("list_objects_v2").paginate(
            Bucket=self._bucket, Prefix=PREFIX
        )
        for page in pages:
            for item in page.get("Contents", []):
                etags[item["Key"]] = item["ETag"].strip('"')
        return etags

    def apply(self, plan: ExportPlan) -> None:
        for item in plan.upload:
            self._client.put_object(
                Bucket=self._bucket,
                Key=item.key,
                Body=item.body,
                ContentType=item.content_type,
            )
        for batch in _batches(plan.delete, DELETE_BATCH):
            self._client.delete_objects(
                Bucket=self._bucket,
                Delete={"Objects": [{"Key": key} for key in batch], "Quiet": True},
            )
        logger.info(
            "knowledge documents exported",
            extra={
                "objects_uploaded": len(plan.upload),
                "objects_deleted": len(plan.delete),
                "objects_unchanged": plan.unchanged,
            },
        )


def _batches(keys: list[str], size: int) -> Iterable[list[str]]:
    for start in range(0, len(keys), size):
        yield keys[start : start + size]
