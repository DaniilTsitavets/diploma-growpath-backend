from dataclasses import dataclass

from app.knowledge_export.documents import section_objects
from app.knowledge_export.ingestion import KnowledgeBaseIngestion
from app.knowledge_export.plan import ExportPlan, make_plan
from app.knowledge_export.storage import DocumentBucket
from app.service.knowledge_model import ExportSection


@dataclass(frozen=True)
class ExportReport:
    plan: ExportPlan
    dry_run: bool
    ingested: bool

    def summary(self) -> str:
        mode = "dry run: nothing written" if self.dry_run else "written"
        ingestion = "ingestion finished" if self.ingested else "no ingestion"
        return (
            f"{len(self.plan.upload)} objects to upload, {len(self.plan.delete)} to delete, "
            f"{self.plan.unchanged} unchanged ({mode}; {ingestion})"
        )


class ExportRunner:
    """Mirrors the database sections into the knowledge base bucket and syncs the base."""

    def __init__(self, bucket: DocumentBucket, ingestion: KnowledgeBaseIngestion) -> None:
        self._bucket = bucket
        self._ingestion = ingestion

    def run(self, sections: list[ExportSection], dry_run: bool) -> ExportReport:
        wanted = [item for section in sections for item in section_objects(section)]
        plan = make_plan(wanted, self._bucket.stored_etags())
        if dry_run or not plan.changed:
            return ExportReport(plan, dry_run, ingested=False)
        self._bucket.apply(plan)
        self._ingestion.run()
        return ExportReport(plan, dry_run, ingested=True)
