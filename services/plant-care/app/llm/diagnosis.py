import logging

from app.llm.guard import ModelGuard
from app.llm.schema import output_schema
from app.llm.transport import ModelPrompt, ModelTransport
from app.service.diagnosis_answer import AnswerPayload, parse_answer
from app.service.diagnosis_model import DiagnosisRequest, ModelAnswer, PhotoReader
from app.service.diagnosis_prompt import build_prompt, ordered_photos
from app.service.errors import Unavailable
from app.service.knowledge_model import RetrievedSection
from app.service.ports import KnowledgeRetriever

DIAGNOSIS_SCHEMA = output_schema(AnswerPayload)


logger = logging.getLogger(__name__)


def knowledge_query(request: DiagnosisRequest) -> str:
    """What the knowledge base is asked: the care of the species, not its possible problems.

    A query about problems pulled in pest and disease articles and the model took them as a hint
    that the plant has one; care facts are only background for the recommendation.
    """
    update = request.update
    answers = {
        "light": update.lighting,
        "soil dryness": update.dry_depth,
        "drainage holes": update.drainage_holes,
        "standing water": update.standing_water_over_1h,
        "watering": update.watering_method,
    }
    known = [
        f"{name} {value.value.replace('_', ' ')}"
        for name, value in answers.items()
        if value != "unknown"
    ]
    return f"{request.species} care: watering, light, soil; {', '.join(known)}"


class LlmDiagnosisModel:
    """The DiagnosisModel port over any provider: prompt, photos, guarded call, parsed answer.

    With a retriever the prompt also carries the knowledge-base sections about the species and
    common problems, so the recommendation rests on the same facts the chat answers from.
    """

    def __init__(
        self,
        transport: ModelTransport,
        guard: ModelGuard,
        photos: PhotoReader,
        retriever: KnowledgeRetriever | None = None,
        kb_sections: int = 0,
    ) -> None:
        self._transport = transport
        self._guard = guard
        self._photos = photos
        self._retriever = retriever
        self._kb_sections = kb_sections

    def _sections(self, request: DiagnosisRequest) -> list[RetrievedSection]:
        if self._retriever is None or self._kb_sections == 0:
            return []
        try:
            return self._retriever.search(
                knowledge_query(request), request.species, self._kb_sections
            )
        except Unavailable:
            logger.warning("diagnosis goes on without knowledge-base sections")
            return []

    def diagnose(self, request: DiagnosisRequest) -> ModelAnswer:
        prompt = build_prompt(request, self._sections(request))
        images = [self._photos.read(photo.storage_key) for photo in ordered_photos(request.photos)]
        model_prompt = ModelPrompt(prompt.system, prompt.user, images, DIAGNOSIS_SCHEMA)
        raw = self._guard.call(
            lambda: self._transport.complete(model_prompt, request.effort, request.temperature)
        )
        return parse_answer(raw)
