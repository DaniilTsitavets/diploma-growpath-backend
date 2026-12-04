import dataclasses
import json
import uuid

import pytest

from app.knowledge_export.documents import (
    GENERAL,
    MAX_METADATA_BYTES,
    PREFIX,
    MetadataTooLarge,
    section_objects,
)
from app.knowledge_export.ingestion import IngestionFailed, KnowledgeBaseIngestion
from app.knowledge_export.plan import make_plan
from app.knowledge_export.run import ExportRunner
from app.knowledge_export.storage import DocumentBucket
from app.service.knowledge_model import ExportSection

URL = "https://www.plantsolve.com/plants/monstera/"
SECTION = ExportSection(
    uuid.UUID(int=1),
    "monstera-care",
    "Monstera care",
    "Monstera Deliciosa",
    "PlantSolve: Monstera Deliciosa",
    URL,
    "CC BY 4.0",
    "Watering",
    "Water weekly.",
)
GENERAL_SECTION = ExportSection(
    uuid.UUID(int=2),
    "overwatering",
    "Overwatering",
    None,
    "PlantSolve: Overwatering",
    URL,
    None,
    "Signs",
    "Yellow leaves.",
)


def test_a_section_becomes_a_text_object_and_a_metadata_file():
    text, metadata = section_objects(SECTION)

    assert text.key == f"{PREFIX}{SECTION.id}.txt"
    assert text.body == b"Monstera care: Watering\n\nWater weekly.\n"
    assert metadata.key == f"{text.key}.metadata.json"
    assert json.loads(metadata.body) == {
        "metadataAttributes": {
            "section_id": str(SECTION.id),
            "document_slug": "monstera-care",
            "species": "monstera deliciosa",
            "title": "Monstera care",
            "heading": "Watering",
            "url": URL,
            "source": "PlantSolve",
            "license": "CC BY 4.0",
        }
    }


def test_a_general_section_is_marked_as_general():
    _, metadata = section_objects(GENERAL_SECTION)

    assert json.loads(metadata.body)["metadataAttributes"]["species"] == GENERAL


def test_a_section_without_a_license_has_no_license_attribute():
    _, metadata = section_objects(GENERAL_SECTION)

    assert "license" not in json.loads(metadata.body)["metadataAttributes"]


def test_long_titles_and_headings_are_shortened_to_fit_the_metadata_limit():
    long_section = dataclasses.replace(
        SECTION, document_title="T" * 200, heading="H" * 200, source_url=URL + "x" * 500
    )

    _, metadata = section_objects(long_section)

    attributes = json.loads(metadata.body)["metadataAttributes"]
    assert len(metadata.body) <= MAX_METADATA_BYTES
    assert attributes["title"].endswith("...") and attributes["heading"].endswith("...")


def test_a_url_that_cannot_fit_is_refused():
    huge = dataclasses.replace(SECTION, source_url="https://www.plantsolve.com/" + "x" * 1000)

    with pytest.raises(MetadataTooLarge):
        section_objects(huge)


def test_the_plan_sends_only_new_and_changed_objects_and_drops_stale_ones():
    objects = section_objects(SECTION)
    stored = {objects[0].key: objects[0].etag, objects[1].key: "outdated", "sections/gone.txt": "x"}

    plan = make_plan(objects, stored)

    assert [item.key for item in plan.upload] == [objects[1].key]
    assert plan.delete == ["sections/gone.txt"]
    assert plan.unchanged == 1 and plan.changed


def test_an_identical_bucket_needs_nothing():
    objects = section_objects(SECTION)

    plan = make_plan(objects, {item.key: item.etag for item in objects})

    assert not plan.changed and plan.unchanged == 2


class FakeS3:
    def __init__(self, stored: dict[str, str] | None = None) -> None:
        self.stored = stored or {}
        self.puts: list[str] = []
        self.deleted: list[str] = []

    def get_paginator(self, name: str):
        assert name == "list_objects_v2"
        return self

    def paginate(self, Bucket: str, Prefix: str):
        contents = [{"Key": key, "ETag": f'"{etag}"'} for key, etag in self.stored.items()]
        return [{"Contents": contents}, {}]

    def put_object(self, **kwargs) -> None:
        self.puts.append(kwargs["Key"])

    def delete_objects(self, Bucket: str, Delete: dict) -> None:
        self.deleted += [item["Key"] for item in Delete["Objects"]]


class FakeAgent:
    def __init__(self, *statuses: str) -> None:
        self.statuses = list(statuses)
        self.started = 0

    def start_ingestion_job(self, **kwargs) -> dict:
        self.started += 1
        return {"ingestionJob": {"ingestionJobId": "job", "status": self.statuses.pop(0)}}

    def get_ingestion_job(self, **kwargs) -> dict:
        status = self.statuses.pop(0)
        return {
            "ingestionJob": {
                "ingestionJobId": "job",
                "status": status,
                "statistics": {"numberOfNewDocumentsIndexed": 2},
                "failureReasons": ["boom"] if status == "FAILED" else [],
            }
        }


def ingestion(agent: FakeAgent, timeout: float = 100) -> KnowledgeBaseIngestion:
    ticks = iter(range(1000))
    return KnowledgeBaseIngestion(
        agent, "kb", "ds", 1, timeout, sleep=lambda seconds: None, clock=lambda: next(ticks)
    )


def runner(s3: FakeS3, agent: FakeAgent) -> ExportRunner:
    return ExportRunner(DocumentBucket(s3, "bucket"), ingestion(agent))


def test_an_export_uploads_the_difference_and_waits_for_the_ingestion():
    s3, agent = FakeS3({"sections/gone.txt": "x"}), FakeAgent("STARTING", "IN_PROGRESS", "COMPLETE")

    report = runner(s3, agent).run([SECTION], dry_run=False)

    assert len(s3.puts) == 2 and s3.deleted == ["sections/gone.txt"]
    assert agent.started == 1 and report.ingested
    assert "2 objects to upload, 1 to delete" in report.summary()


def test_nothing_changed_means_no_ingestion():
    objects = section_objects(SECTION)
    s3 = FakeS3({item.key: item.etag for item in objects})
    agent = FakeAgent()

    report = runner(s3, agent).run([SECTION], dry_run=False)

    assert agent.started == 0 and not s3.puts and not report.ingested


def test_a_dry_run_writes_nothing_and_starts_no_ingestion():
    s3, agent = FakeS3(), FakeAgent()

    report = runner(s3, agent).run([SECTION], dry_run=True)

    assert not s3.puts and agent.started == 0
    assert report.plan.changed and "dry run" in report.summary()


def test_a_failed_ingestion_is_reported():
    with pytest.raises(IngestionFailed, match="boom"):
        ingestion(FakeAgent("STARTING", "FAILED")).run()


def test_an_ingestion_that_never_finishes_times_out():
    with pytest.raises(IngestionFailed, match="timeout"):
        ingestion(FakeAgent("STARTING", *["IN_PROGRESS"] * 50), timeout=5).run()


def test_a_page_without_contents_is_an_empty_bucket():
    assert DocumentBucket(FakeS3(), "bucket").stored_etags() == {}
