from datetime import date
from pathlib import Path

import pytest

from app.knowledge_import.__main__ import DEFAULT_BLOGS_FILE
from app.knowledge_import.blogs import read_blog_slugs
from app.knowledge_import.convert import (
    BLOG_PREFIX,
    ConversionError,
    blog_document_slug,
    convert_blog,
)
from app.knowledge_import.run import ImportRunner
from tests.unit.knowledge_fakes import FakeKnowledgeUnitOfWork
from tests.unit.plantsolve_data import FakeSource, load_fixture

DAY = date(2026, 12, 4)
SLUG = "thrips-on-houseplants"


def sections(record: dict | None = None) -> dict[str, str]:
    document = convert_blog(record or load_fixture("blog"), SLUG, DAY)
    return {section.heading: section.body for section in document.sections}


def test_a_blog_becomes_a_general_document_with_its_source_and_license():
    document = convert_blog(load_fixture("blog"), SLUG, DAY)

    assert document.slug == f"{BLOG_PREFIX}{SLUG}"
    assert document.species is None
    assert document.title == "Thrips on Houseplants: How to Identify and Treat Them (PlantSolve)"
    assert document.source_url == "https://www.plantsolve.com/blog/thrips-on-houseplants/"
    assert document.license == "CC BY 4.0"
    assert document.imported_on == DAY


def test_the_sections_follow_the_article_and_end_with_its_faq():
    parts = sections()

    assert list(parts) == [
        "Quick answer",
        "Key takeaways",
        "Overview",
        "How to Identify Thrips",
        "Treatment Options",
        "FAQ: How do I know if my plant has thrips?",
    ]
    assert parts["Key takeaways"].startswith("- Look for silvery streaking")
    assert (
        parts["Overview"] == "Thrips are tiny insects that are often mistaken for something else."
    )


def test_lists_and_table_rows_keep_their_own_lines_without_markup():
    parts = sections()

    assert (
        parts["How to Identify Thrips"]
        == "Tap a branch over white paper.\nSilver streaks\nCurled new leaves"
    )
    assert (
        parts["Treatment Options"]
        == "Step 1\nIsolate the plant.\nMethod | Frequency\nInsecticidal soap | Weekly"
    )


def test_a_long_slug_is_cut_with_a_digest_and_stays_unique():
    long_slug = "potted-" + "very-long-article-name-" * 4
    other = long_slug + "x"

    first, second = blog_document_slug(long_slug), blog_document_slug(other)

    assert len(first) <= 64 and first.startswith(BLOG_PREFIX)
    assert first != second


@pytest.mark.parametrize("field", ["h1", "seoTitle"])
def test_an_article_without_a_title_is_refused(field: str):
    record = {**load_fixture("blog"), "h1": "", "seoTitle": ""}
    record.pop(field, None)

    with pytest.raises(ConversionError):
        convert_blog(record, SLUG, DAY)


def test_an_article_for_another_slug_is_refused():
    with pytest.raises(ConversionError):
        convert_blog(load_fixture("blog"), "other-article", DAY)


def test_the_blog_list_skips_comments_and_refuses_bad_or_repeated_slugs(tmp_path: Path):
    path = tmp_path / "blogs.txt"
    path.write_text("# header\n\nfirst-article\nsecond-article  # trailing\n", encoding="utf-8")

    assert read_blog_slugs(path) == ["first-article", "second-article"]

    path.write_text("Bad Slug\n", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid blog slug"):
        read_blog_slugs(path)
    path.write_text("same\nsame\n", encoding="utf-8")
    with pytest.raises(ValueError, match="twice"):
        read_blog_slugs(path)


def test_the_shipped_blog_list_is_valid():
    assert len(read_blog_slugs(DEFAULT_BLOGS_FILE)) > 100


def run(source: FakeSource, blogs: list[str], unit_of_work: FakeKnowledgeUnitOfWork):
    return ImportRunner(source, lambda: unit_of_work, [], lambda: DAY, False, blogs).run()


def test_listed_blogs_are_stored_and_are_not_reported_as_stale():
    unit_of_work = FakeKnowledgeUnitOfWork()

    report = run(FakeSource(), [SLUG], unit_of_work)

    assert f"{BLOG_PREFIX}{SLUG}" in report.created
    assert report.stale == [] and report.succeeded


def test_a_blog_that_cannot_be_fetched_is_reported_and_the_rest_go_on():
    unit_of_work = FakeKnowledgeUnitOfWork()
    source = FakeSource()

    report = run(source, ["missing-article", SLUG], unit_of_work)

    assert list(report.failed) == [f"{BLOG_PREFIX}missing-article"]
    assert f"{BLOG_PREFIX}{SLUG}" in report.created


def test_a_second_run_changes_nothing():
    unit_of_work = FakeKnowledgeUnitOfWork()
    run(FakeSource(), [SLUG], unit_of_work)

    report = run(FakeSource(), [SLUG], unit_of_work)

    assert f"{BLOG_PREFIX}{SLUG}" in report.unchanged and not report.created
