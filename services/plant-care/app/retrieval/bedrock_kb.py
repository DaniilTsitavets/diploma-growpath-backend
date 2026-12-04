import logging
import time
import uuid
from collections.abc import Mapping
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from app.service.errors import Unavailable
from app.service.knowledge_model import RetrievedSection

logger = logging.getLogger(__name__)
GENERAL = "general"


class BedrockKnowledgeRetriever:
    """Amazon Bedrock Knowledge Base `Retrieve`; the citation fields come with each result."""

    def __init__(self, client, knowledge_base_id: str, min_score: float, candidates: int) -> None:
        self._client = client
        self._knowledge_base_id = knowledge_base_id
        self._min_score = min_score
        self._candidates = candidates

    def search(self, question: str, species: str, limit: int) -> list[RetrievedSection]:
        started = time.monotonic()
        try:
            response = self._client.retrieve(
                knowledgeBaseId=self._knowledge_base_id,
                retrievalQuery={"text": question},
                retrievalConfiguration={
                    "vectorSearchConfiguration": {
                        "numberOfResults": self._candidates,
                        "filter": _species_filter(species),
                    }
                },
            )
        except (ClientError, BotoCoreError) as error:
            logger.warning("knowledge base call failed", extra={"error": type(error).__name__})
            raise Unavailable("the knowledge base did not answer") from error
        sections = self._sections(response.get("retrievalResults", []), limit)
        logger.info(
            "outgoing call to knowledge base",
            extra={
                "target": "bedrock-kb",
                "duration_ms": round((time.monotonic() - started) * 1000),
                "candidates": len(response.get("retrievalResults", [])),
                "sections_found": len(sections),
            },
        )
        return sections

    def _sections(self, results: list[Mapping[str, Any]], limit: int) -> list[RetrievedSection]:
        """Best first, one entry per section: a long section may come back in several chunks."""
        found: list[RetrievedSection] = []
        seen: set[uuid.UUID] = set()
        for result in sorted(results, key=lambda item: item.get("score", 0), reverse=True):
            if result.get("score", 0) < self._min_score:
                break
            section = _section_of(result)
            if section is not None and section.id not in seen:
                seen.add(section.id)
                found.append(section)
            if len(found) == limit:
                break
        return found


def _species_filter(species: str) -> dict:
    return {
        "orAll": [
            {"equals": {"key": "species", "value": species.lower()}},
            {"equals": {"key": "species", "value": GENERAL}},
        ]
    }


def _section_of(result: Mapping[str, Any]) -> RetrievedSection | None:
    metadata = result.get("metadata") or {}
    text = (result.get("content") or {}).get("text")
    try:
        return RetrievedSection(
            id=uuid.UUID(str(metadata["section_id"])),
            document_title=str(metadata["title"]),
            source_url=str(metadata["url"]),
            source_name=str(metadata["source"]),
            license=str(metadata["license"]) if metadata.get("license") else None,
            heading=str(metadata["heading"]),
            body=text.strip(),
        )
    except (KeyError, ValueError, AttributeError):
        logger.warning("a knowledge base result without usable metadata was skipped")
        return None
