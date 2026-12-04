import pytest

from app.main import create_app
from app.retrieval.bedrock_kb import BedrockKnowledgeRetriever
from app.retrieval.pg import PgKnowledgeRetriever
from tests.unit.fake_queue import FakeQueue
from tests.unit.fake_storage import FakePhotoStorage
from tests.unit.settings import make_settings


def build(**overrides):
    settings = make_settings(**overrides.pop("settings", {}))
    return create_app(settings, FakeQueue(), photo_storage=FakePhotoStorage(), **overrides)


def test_the_chat_is_built_from_the_settings():
    app = build(
        settings={
            "chat_top_k": 2,
            "chat_min_rank": 1.5,
            "chat_history_turns": 1,
            "chat_history_max_page_size": 7,
        }
    )

    service = app.state.chat_service
    assert (service._top_k, service._history_turns, service._max_page_size) == (2, 1, 7)
    assert isinstance(service._retriever, PgKnowledgeRetriever)
    assert service._retriever._min_rank == 1.5


def test_the_bedrock_kb_retriever_is_built_from_the_settings(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")

    app = build(
        settings={"retriever_provider": "bedrock_kb", "kb_id": "KB123", "chat_kb_min_score": 0.6}
    )

    retriever = app.state.chat_service._retriever
    assert isinstance(retriever, BedrockKnowledgeRetriever)
    assert (retriever._knowledge_base_id, retriever._min_score) == ("KB123", 0.6)


def test_the_bedrock_kb_retriever_needs_a_knowledge_base_id():
    with pytest.raises(ValueError, match="PLANT_CARE_KB_ID"):
        make_settings(retriever_provider="bedrock_kb")


def test_the_chat_and_the_diagnosis_share_the_circuit_breaker_and_the_bulkhead():
    app = build()

    diagnosis_guard = app.state.diagnosis_service._model._guard
    assert app.state.chat_service._model._guard is diagnosis_guard


def test_the_chat_uses_the_same_effort_policy_as_the_diagnosis():
    app = build()

    assert app.state.chat_service._effort_policy is app.state.diagnosis_service._effort_policy
