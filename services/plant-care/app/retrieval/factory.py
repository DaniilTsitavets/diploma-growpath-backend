from collections.abc import Callable

import boto3
from botocore.config import Config

from app.config import Settings
from app.retrieval.bedrock_kb import BedrockKnowledgeRetriever
from app.retrieval.pg import PgKnowledgeRetriever
from app.service.ports import KnowledgeRetriever, UnitOfWork


def create_retriever(
    settings: Settings, unit_of_work: Callable[[], UnitOfWork]
) -> KnowledgeRetriever:
    if settings.retriever_provider == "bedrock_kb":
        assert settings.kb_id
        client = boto3.client(
            "bedrock-agent-runtime",
            region_name=settings.aws_region,
            config=Config(
                connect_timeout=settings.aws_connect_timeout_seconds,
                read_timeout=settings.kb_timeout_seconds,
                retries={"max_attempts": settings.aws_max_attempts, "mode": "standard"},
            ),
        )
        return BedrockKnowledgeRetriever(
            client, settings.kb_id, settings.chat_kb_min_score, settings.kb_candidates
        )
    return PgKnowledgeRetriever(unit_of_work, settings.chat_min_rank)
