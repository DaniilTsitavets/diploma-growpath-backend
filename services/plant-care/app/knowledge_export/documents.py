import hashlib
import json
from dataclasses import dataclass

from app.service.knowledge_model import ExportSection

PREFIX = "sections/"
GENERAL = "general"
# The knowledge base silently ignores a document whose metadata file is larger than 1024 bytes.
MAX_METADATA_BYTES = 1000
_SHRINK_STEPS = (120, 80, 50)


class MetadataTooLarge(Exception):
    """The citation fields of a section cannot be fitted into the metadata limit."""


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

    The metadata carries what a citation and the species filter need, so no database is read
    at search time.
    """
    key = f"{PREFIX}{section.id}.txt"
    text = f"{section.document_title}: {section.heading}\n\n{section.body}\n"
    return [
        ExportObject(key, text.encode(), "text/plain; charset=utf-8"),
        ExportObject(f"{key}.metadata.json", _metadata(section), "application/json"),
    ]


def _metadata(section: ExportSection) -> bytes:
    source = section.source_title.split(":", 1)[0].strip()
    for limit in (None, *_SHRINK_STEPS):
        attributes = {
            "section_id": str(section.id),
            "document_slug": section.document_slug,
            "species": (section.species or GENERAL).lower(),
            "title": _shorten(section.document_title, limit),
            "heading": _shorten(section.heading, limit),
            "url": section.source_url,
            "source": source,
        }
        if section.license:
            attributes["license"] = section.license
        body = json.dumps({"metadataAttributes": attributes}, sort_keys=True).encode()
        if len(body) <= MAX_METADATA_BYTES:
            return body
    raise MetadataTooLarge(f"the metadata of section {section.id} is {len(body)} bytes")


def _shorten(text: str, limit: int | None) -> str:
    if limit is None or len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."
