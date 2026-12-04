import hashlib
import json
from dataclasses import dataclass

from app.service.knowledge_model import ExportSection

PREFIX = "sections/"
GENERAL = "general"


@dataclass(frozen=True)
class ExportObject:
    key: str
    body: bytes
    content_type: str

    @property
    def etag(self) -> str:
        """The ETag S3 gives a single-part upload without KMS: the MD5 of the body."""
        return hashlib.md5(self.body, usedforsecurity=False).hexdigest()


def section_objects(section: ExportSection) -> list[ExportObject]:
    """The text of a section and the metadata file the knowledge base reads next to it.

    The metadata stays small: the index filters on it, and the rest of a citation is
    read back from the database by `section_id`.
    """
    key = f"{PREFIX}{section.id}.txt"
    text = f"{section.document_title}: {section.heading}\n\n{section.body}\n"
    metadata = {
        "metadataAttributes": {
            "section_id": str(section.id),
            "document_slug": section.document_slug,
            "species": (section.species or GENERAL).lower(),
        }
    }
    return [
        ExportObject(key, text.encode(), "text/plain; charset=utf-8"),
        ExportObject(
            f"{key}.metadata.json",
            json.dumps(metadata, sort_keys=True).encode(),
            "application/json",
        ),
    ]
