from dataclasses import dataclass
from typing import Protocol

from app.service.diagnosis_model import Image
from app.service.model import ModelEffort


class ModelCallFailed(Exception):
    """A provider call failed; counted by the circuit breaker."""


class TransientModelError(ModelCallFailed):
    """Timeout, connection error, throttling or a 5xx answer: worth one more try."""


class ModelThrottled(ModelCallFailed):
    """The provider refused the call because a rate or quota limit was hit.

    Not a TransientModelError: it is retried with its own, longer pauses and it does not count
    against the circuit breaker, because the model itself is healthy.
    """


class PermanentModelError(ModelCallFailed):
    """The provider rejected the request or answered in an unusable shape."""


@dataclass(frozen=True)
class ModelPrompt:
    system: str
    user: str
    images: list[Image]
    output_schema: dict | None = None


class ModelTransport(Protocol):
    def complete(
        self, prompt: ModelPrompt, effort: ModelEffort, temperature: float | None = None
    ) -> str:
        """The text of the model's reply; no temperature means the provider default.

        With an output schema in the prompt a provider that can force structured output
        returns the JSON object as text; the others ignore the schema.

        Raises ModelCallFailed.
        """
        ...
