from pathlib import Path

from app.knowledge_import.source import SLUG


def read_blog_slugs(path: Path) -> list[str]:
    """One PlantSolve blog slug per line; blanks and `#` comments are skipped."""
    slugs: list[str] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        slug = line.split("#", 1)[0].strip()
        if not slug:
            continue
        if not SLUG.fullmatch(slug):
            raise ValueError(f"{path}:{number}: invalid blog slug {slug!r}")
        if slug in slugs:
            raise ValueError(f"{path}:{number}: blog slug {slug!r} is listed twice")
        slugs.append(slug)
    return slugs
