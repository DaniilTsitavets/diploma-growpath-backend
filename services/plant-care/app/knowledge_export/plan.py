from dataclasses import dataclass

from app.knowledge_export.documents import ExportObject


@dataclass(frozen=True)
class ExportPlan:
    upload: list[ExportObject]
    delete: list[str]
    unchanged: int

    @property
    def changed(self) -> bool:
        return bool(self.upload or self.delete)


def make_plan(wanted: list[ExportObject], stored: dict[str, str]) -> ExportPlan:
    """Compare what the database says with the stored ETags; only differences are sent."""
    upload = [item for item in wanted if stored.get(item.key) != item.etag]
    wanted_keys = {item.key for item in wanted}
    stale = sorted(key for key in stored if key not in wanted_keys)
    return ExportPlan(upload, stale, len(wanted) - len(upload))
