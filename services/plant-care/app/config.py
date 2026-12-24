from typing import Annotated, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.service.dominance import Support


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PLANT_CARE_", protected_namespaces=("settings_",))

    service_name: str = "plant-care"
    log_level: str = "INFO"
    database_url: SecretStr
    db_pool_size: int = Field(default=5, ge=1)
    db_max_overflow: int = Field(default=10, ge=0)
    db_pool_timeout_seconds: float = Field(default=30.0, gt=0)
    aws_region: str = "us-east-1"
    aws_endpoint_url: str | None = None
    aws_connect_timeout_seconds: float = 2.0
    aws_read_timeout_seconds: float = 5.0
    aws_max_attempts: int = 3

    order_placed_queue_url: str
    ticket_events_queue_url: str
    consumer_wait_seconds: int = 5
    consumer_batch_size: int = 5
    consumer_interval_seconds: float = 0.5

    unavailable_retry_after_seconds: int = 5
    entitlement_url: str
    entitlement_connect_timeout_seconds: float = 1.0
    entitlement_read_timeout_seconds: float = 5.0
    entitlement_max_connections: int = 20
    entitlement_max_attempts: int = 2
    entitlement_retry_base_delay_seconds: float = 0.1
    entitlement_retry_max_delay_seconds: float = 1.0
    entitlement_breaker_failure_threshold: int = 5
    entitlement_breaker_reset_seconds: float = 10.0

    escalation_topic_arn: str
    # Must equal the expert reservation TTL of the entitlement service: the repeater releases the
    # reservation when this much time has passed since the escalation.
    expert_reservation_ttl_seconds: int = 86400
    # Far above any clock skew between the plant-care and expert-consultation databases.
    escalation_ack_margin_seconds: int = 900
    escalation_history_limit: int = 10
    escalation_repeater_interval_seconds: float = 10.0
    escalation_repeater_grace_seconds: float = 30.0
    escalation_repeater_batch_size: int = 50

    # `mock` needs no key; its behaviour is chosen with `model_mock_behavior` (see app.model.mock).
    model_provider: Literal["openrouter", "bedrock", "mock"] = "mock"
    model_mock_behavior: Literal[
        "complete", "clarify", "clarify_no_dominant", "split", "unavailable", "malformed"
    ] = "complete"
    # The application decides dominance from the `support` labels of the model: the first candidate
    # must have `diagnosis_dominant_support` and no other may have one of `diagnosis_rival_supports`
    # (comma-separated in the environment).
    diagnosis_dominant_support: Support = Support.HIGH
    diagnosis_rival_supports: Annotated[frozenset[Support], NoDecode] = frozenset(
        {Support.MEDIUM, Support.HIGH}
    )
    # Model calls per diagnosis attempt, the same for every tier. With 2 or more they run in
    # parallel at `diagnosis_sample_temperature` and one attempt still spends one unit of AI quota.
    diagnosis_samples: int = Field(default=1, ge=1)
    diagnosis_sample_temperature: float = Field(default=0.7, gt=0, le=1)
    # Knowledge-base sections added to the diagnosis prompt for the recommendation; 0 turns it off.
    diagnosis_kb_sections: int = Field(default=3, ge=0, le=4)
    # Earlier updates of the journal that calibrate the watering interval, newest first.
    watering_history_limit: int = Field(default=6, ge=0)
    openrouter_api_key: SecretStr | None = None
    openrouter_model: str | None = None
    # The chat needs no vision input; falls back to `openrouter_model` when unset.
    openrouter_chat_model: str | None = None
    openrouter_url: str = "https://openrouter.ai/api/v1/chat/completions"
    bedrock_model_id: str | None = None
    # Reasoning tokens count against the output limit, so Nova needs far more than the answer.
    bedrock_max_output_tokens: int = Field(default=8000, ge=1)
    # Nova's `maxReasoningEffort` for each model effort, or "off". At `high` Nova ignores the time
    # limit in practice (36 s for a one-word answer in a probe), so both default to `low`;
    # the consensus of several samples makes up for the shallower reasoning.
    bedrock_reasoning_effort_medium: Literal["off", "low", "medium", "high"] = "low"
    bedrock_reasoning_effort_high: Literal["off", "low", "medium", "high"] = "low"
    model_connect_timeout_seconds: float = 2.0
    model_timeout_seconds: float = 30.0
    model_max_attempts: int = 2
    model_retry_base_delay_seconds: float = 0.2
    model_retry_max_delay_seconds: float = 1.0
    # Throttled calls wait longer before a retry: provider limits refill over seconds.
    model_throttle_max_attempts: int = Field(default=3, ge=1)
    model_throttle_retry_base_delay_seconds: float = Field(default=1.0, ge=0)
    model_throttle_retry_max_delay_seconds: float = Field(default=4.0, ge=0)
    # Calls a minute this process may make to the model; 0 means no limit. Set it to the account
    # quota divided by the replicas (Amazon Nova 2 Lite: 20 a minute through the EU profile).
    model_requests_per_minute: int = Field(default=0, ge=0)
    model_rate_limit_wait_seconds: float = Field(default=10.0, gt=0)
    model_breaker_failure_threshold: int = 5
    model_breaker_reset_seconds: float = 30.0
    model_bulkhead_size: int = 4
    model_max_output_tokens: int = 1500
    model_photo_max_bytes: int = 5_000_000

    photos_bucket: str = "growpath-photos"
    # Presigned URLs are opened by the client, not by the service, so they may need a host
    # that differs from the one the service itself uses to reach the object store.
    photos_public_endpoint_url: str | None = None
    photo_url_ttl_seconds: int = 900
    photo_allowed_content_types: tuple[str, ...] = ("image/jpeg", "image/png", "image/webp")

    journals_default_page_size: int = 50
    journals_max_page_size: int = 100

    feed_default_page_size: int = 20
    feed_max_page_size: int = 100

    # At most 4: `chat_turn_sources.rank` is limited to 1-4 by a CHECK.
    chat_top_k: int = Field(default=4, ge=1, le=4)
    # Minimum ts_rank_cd of a full-text match to count as relevant; see docs/chat-retrieval.md.
    chat_min_rank: float = Field(default=0.8, ge=0)
    retriever_provider: Literal["pg", "bedrock_kb"] = "pg"
    kb_id: str | None = None
    # Minimum score of a Knowledge Base match; its scale differs from `chat_min_rank`.
    # Unrelated questions scored about 0.55 and relevant ones 0.85 and above in a probe.
    chat_kb_min_score: float = Field(default=0.7, ge=0, le=1)
    # Results asked for, so that chunks of one section still leave `chat_top_k` sections.
    kb_candidates: int = Field(default=12, ge=1, le=100)
    kb_timeout_seconds: float = Field(default=5.0, gt=0)
    chat_history_turns: int = Field(default=3, ge=0)
    chat_history_answer_chars: int = Field(default=1000, ge=1)
    chat_model_timeout_seconds: float = Field(default=8.0, gt=0)
    chat_history_default_page_size: int = 20
    chat_history_max_page_size: int = 100

    @field_validator("diagnosis_rival_supports", mode="before")
    @classmethod
    def _split_rival_supports(cls, value: object) -> object:
        if isinstance(value, str):
            return [label.strip() for label in value.split(",")]
        return value

    @model_validator(mode="after")
    def _require_acceptance_window(self) -> Self:
        if not 0 < self.escalation_ack_margin_seconds < self.expert_reservation_ttl_seconds:
            raise ValueError("the ack margin must be positive and shorter than the reservation TTL")
        return self

    @model_validator(mode="after")
    def _require_bulkhead_for_samples(self) -> Self:
        # The bulkhead never queues, so an attempt wider than it would reject its own samples.
        if self.model_bulkhead_size < self.diagnosis_samples:
            raise ValueError("the model bulkhead must hold at least one slot per diagnosis sample")
        return self

    @model_validator(mode="after")
    def _require_provider_settings(self) -> Self:
        if self.model_provider == "openrouter":
            key = self.openrouter_api_key
            if key is None or not key.get_secret_value():
                raise ValueError("PLANT_CARE_OPENROUTER_API_KEY is required for openrouter")
            if not self.openrouter_model:
                raise ValueError("PLANT_CARE_OPENROUTER_MODEL is required for openrouter")
        if self.retriever_provider == "bedrock_kb" and not self.kb_id:
            raise ValueError("PLANT_CARE_KB_ID is required for the bedrock_kb retriever")
        if self.model_provider == "bedrock" and not self.bedrock_model_id:
            raise ValueError("PLANT_CARE_BEDROCK_MODEL_ID is required for bedrock")
        return self
