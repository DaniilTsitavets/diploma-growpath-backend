import json
import logging
import time

from botocore.exceptions import BotoCoreError, ClientError

from app.llm.transport import (
    ModelPrompt,
    ModelThrottled,
    PermanentModelError,
    TransientModelError,
)
from app.service.model import ModelEffort

logger = logging.getLogger(__name__)

THROTTLE_CODES = frozenset(
    {"ThrottlingException", "ServiceQuotaExceededException", "TooManyRequestsException"}
)
TRANSIENT_CODES = frozenset(
    {
        "ServiceUnavailableException",
        "ModelTimeoutException",
        "InternalServerException",
        "ModelNotReadyException",
    }
)
IMAGE_FORMATS = {"image/jpeg": "jpeg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}
ANSWER_TOOL = "answer"


class BedrockTransport:
    """Amazon Nova through the Bedrock Converse API; credentials come from the default AWS chain."""

    def __init__(
        self,
        client,
        model_id: str,
        max_output_tokens: int,
        reasoning_efforts: dict[ModelEffort, str],
    ) -> None:
        self._client = client
        self._model_id = model_id
        self._max_output_tokens = max_output_tokens
        self._reasoning_efforts = reasoning_efforts

    def complete(
        self, prompt: ModelPrompt, effort: ModelEffort, temperature: float | None = None
    ) -> str:
        started = time.monotonic()
        reasoning_effort = self._reasoning_efforts[effort]
        request = {
            "modelId": self._model_id,
            "system": [{"text": prompt.system}],
            "messages": [{"role": "user", "content": self._content(prompt)}],
            "additionalModelRequestFields": {"reasoningConfig": self._reasoning(reasoning_effort)},
            **self._sampling(reasoning_effort, temperature),
            **self._forced_tool(prompt.output_schema),
        }
        try:
            response = self._client.converse(**request)
        except ClientError as error:
            code = error.response.get("Error", {}).get("Code", "")
            self._log(started, outcome=code)
            if code in THROTTLE_CODES:
                logger.warning("model throttled", extra={"target": "bedrock", "error_code": code})
                raise ModelThrottled(code) from error
            if code in TRANSIENT_CODES:
                raise TransientModelError(code) from error
            raise PermanentModelError(code) from error
        except BotoCoreError as error:
            self._log(started, outcome=type(error).__name__)
            raise TransientModelError from error
        self._log(
            started,
            outcome="ok",
            stop_reason=response.get("stopReason"),
            output_tokens=response.get("usage", {}).get("outputTokens"),
        )
        return self._answer_of(response, structured=prompt.output_schema is not None)

    @staticmethod
    def _reasoning(reasoning_effort: str) -> dict:
        if reasoning_effort == "off":
            return {"type": "disabled"}
        return {"type": "enabled", "maxReasoningEffort": reasoning_effort}

    def _sampling(self, reasoning_effort: str, temperature: float | None) -> dict:
        # Nova rejects maxTokens and temperature at the high reasoning effort.
        if reasoning_effort == "high":
            return {}
        config: dict = {"maxTokens": self._max_output_tokens}
        if temperature is not None:
            config["temperature"] = temperature
        return {"inferenceConfig": config}

    @staticmethod
    def _forced_tool(schema: dict | None) -> dict:
        """A forced tool call makes Nova answer with a ready JSON object and reason much shorter."""
        if schema is None:
            return {}
        spec = {
            "name": ANSWER_TOOL,
            "description": "Submit the final answer.",
            "inputSchema": {"json": schema},
        }
        return {
            "toolConfig": {
                "tools": [{"toolSpec": spec}],
                "toolChoice": {"tool": {"name": ANSWER_TOOL}},
            }
        }

    @staticmethod
    def _content(prompt: ModelPrompt) -> list[dict]:
        content: list[dict] = []
        for image in prompt.images:
            image_format = IMAGE_FORMATS.get(image.media_type)
            if image_format is None:
                raise PermanentModelError("unsupported image type")
            content.append({"image": {"format": image_format, "source": {"bytes": image.data}}})
        content.append({"text": prompt.user})
        return content

    @staticmethod
    def _answer_of(response: dict, structured: bool) -> str:
        if response.get("stopReason") == "malformed_tool_use":
            raise TransientModelError("malformed tool use")
        try:
            blocks = response["output"]["message"]["content"]
        except (KeyError, TypeError) as error:
            raise PermanentModelError("unexpected response shape") from error
        if structured:
            for block in blocks:
                if "toolUse" in block:
                    return json.dumps(block["toolUse"]["input"])
            raise PermanentModelError("the response has no tool call")
        text = "".join(block["text"] for block in blocks if "text" in block)
        if not text:
            raise PermanentModelError("the response has no text")
        return text

    @staticmethod
    def _log(started: float, **result: object) -> None:
        logger.info(
            "outgoing call to model",
            extra={
                "target": "bedrock",
                "duration_ms": round((time.monotonic() - started) * 1000),
                **result,
            },
        )
