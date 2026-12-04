import argparse
import logging
import sys
from collections.abc import Sequence
from functools import partial

import boto3
from growpath_observability import configure_logging
from sqlalchemy.orm import sessionmaker

from app.db import create_engine_for_url
from app.knowledge_export.ingestion import IngestionFailed, KnowledgeBaseIngestion
from app.knowledge_export.run import ExportRunner
from app.knowledge_export.settings import ExportSettings
from app.knowledge_export.storage import DocumentBucket
from app.repository.unit_of_work import SqlAlchemyUnitOfWork

logger = logging.getLogger(__name__)


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m app.knowledge_export",
        description="Export the knowledge sections to the Bedrock knowledge base and sync it.",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="compare with the bucket, write nothing"
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    settings = ExportSettings()
    configure_logging(settings.service_name, settings.log_level)
    runner = ExportRunner(
        DocumentBucket(
            boto3.client("s3", region_name=settings.aws_region), settings.kb_documents_bucket
        ),
        KnowledgeBaseIngestion(
            boto3.client("bedrock-agent", region_name=settings.aws_region),
            settings.kb_id,
            settings.kb_data_source_id,
            settings.kb_ingestion_poll_seconds,
            settings.kb_ingestion_timeout_seconds,
        ),
    )
    engine = create_engine_for_url(settings.database_url)
    try:
        with partial(SqlAlchemyUnitOfWork, sessionmaker(engine))() as uow:
            sections = uow.knowledge.export_sections()
        report = runner.run(sections, args.dry_run)
    except IngestionFailed as error:
        logger.error("knowledge export failed", extra={"reason": str(error)})
        return 1
    finally:
        engine.dispose()
    print(report.summary())
    return 0


if __name__ == "__main__":
    sys.exit(main())
