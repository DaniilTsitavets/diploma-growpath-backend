from collections.abc import Callable

from app.service.knowledge_model import RetrievedSection
from app.service.ports import UnitOfWork


class PgKnowledgeRetriever:
    """Full-text search over the sections stored in the service database."""

    def __init__(self, unit_of_work: Callable[[], UnitOfWork], min_rank: float) -> None:
        self._unit_of_work = unit_of_work
        self._min_rank = min_rank

    def search(self, question: str, species: str, limit: int) -> list[RetrievedSection]:
        with self._unit_of_work() as uow:
            return uow.knowledge.search(question, species, limit, self._min_rank)
