import uuid

import pytest
from botocore.exceptions import ClientError, ConnectTimeoutError

from app.retrieval.bedrock_kb import BedrockKnowledgeRetriever
from app.service.errors import Unavailable


def result(score: float, number: int = 1, **metadata: str) -> dict:
    attributes = {
        "section_id": str(uuid.UUID(int=number)),
        "title": f"Guide {number}",
        "heading": f"Part {number}",
        "url": f"https://www.plantsolve.com/blog/guide-{number}/",
        "source": "PlantSolve",
        "license": "CC BY 4.0",
        **metadata,
    }
    return {"score": score, "metadata": attributes, "content": {"text": f"  text {number}  "}}


class StubKnowledgeBase:
    def __init__(self, results: list[dict] | None = None, error: Exception | None = None) -> None:
        self.results = results or []
        self.error = error
        self.calls: list[dict] = []

    def retrieve(self, **kwargs) -> dict:
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return {"retrievalResults": self.results}


def retriever(client: StubKnowledgeBase, min_score: float = 0.7) -> BedrockKnowledgeRetriever:
    return BedrockKnowledgeRetriever(client, "KB1", min_score, candidates=12)


def test_a_result_becomes_a_section_with_its_citation_fields():
    client = StubKnowledgeBase([result(0.9)])

    (section,) = retriever(client).search("How to water?", "Basil", 4)

    assert section.id == uuid.UUID(int=1)
    assert (section.document_title, section.heading) == ("Guide 1", "Part 1")
    assert section.source_url == "https://www.plantsolve.com/blog/guide-1/"
    assert (section.source_name, section.license, section.body) == (
        "PlantSolve",
        "CC BY 4.0",
        "text 1",
    )


def test_the_question_is_sent_with_the_species_or_general_filter_and_the_candidate_count():
    client = StubKnowledgeBase()

    retriever(client).search("How to water?", "Monstera Deliciosa", 4)

    (call,) = client.calls
    assert call["knowledgeBaseId"] == "KB1"
    assert call["retrievalQuery"] == {"text": "How to water?"}
    configuration = call["retrievalConfiguration"]["vectorSearchConfiguration"]
    assert configuration["numberOfResults"] == 12
    assert configuration["filter"] == {
        "orAll": [
            {"equals": {"key": "species", "value": "monstera deliciosa"}},
            {"equals": {"key": "species", "value": "general"}},
        ]
    }


def test_matches_below_the_minimum_score_are_left_out():
    client = StubKnowledgeBase([result(0.91, 1), result(0.7, 2), result(0.55, 3)])

    found = retriever(client, min_score=0.7).search("q", "Basil", 4)

    assert [section.id.int for section in found] == [1, 2]


def test_an_unrelated_question_finds_nothing():
    client = StubKnowledgeBase([result(0.57, 1), result(0.55, 2)])

    assert retriever(client).search("How to bake bread?", "Basil", 4) == []


def test_chunks_of_one_section_count_once_and_the_best_comes_first():
    client = StubKnowledgeBase([result(0.8, 1), result(0.95, 2), result(0.9, 1)])

    found = retriever(client).search("q", "Basil", 4)

    assert [section.id.int for section in found] == [2, 1]
    assert found[1].body == "text 1"


def test_at_most_the_limit_of_sections_is_returned():
    client = StubKnowledgeBase([result(0.9 - n / 100, n) for n in range(1, 8)])

    assert len(retriever(client).search("q", "Basil", 3)) == 3


def test_a_result_without_usable_metadata_is_skipped():
    broken = result(0.99, 9)
    del broken["metadata"]["section_id"]
    not_a_uuid = result(0.98, 8, section_id="nope")
    client = StubKnowledgeBase([broken, not_a_uuid, result(0.9, 1)])

    found = retriever(client).search("q", "Basil", 4)

    assert [section.id.int for section in found] == [1]


def test_a_section_without_a_license_has_none():
    client = StubKnowledgeBase([result(0.9, license="")])

    assert retriever(client).search("q", "Basil", 4)[0].license is None


@pytest.mark.parametrize(
    "error",
    [
        ClientError({"Error": {"Code": "ThrottlingException", "Message": "x"}}, "Retrieve"),
        ConnectTimeoutError(endpoint_url="https://bedrock.test"),
    ],
)
def test_a_failed_call_means_the_knowledge_base_is_unavailable(error: Exception):
    with pytest.raises(Unavailable):
        retriever(StubKnowledgeBase(error=error)).search("q", "Basil", 4)
