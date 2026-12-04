import uuid
from collections.abc import Collection
from datetime import date, datetime, timedelta
from typing import Any, Protocol, Self

from app.service.chat_model import ChatTurn, NewChatTurn
from app.service.knowledge_model import DocumentDraft, RetrievedSection, SyncResult
from app.service.model import (
    Diagnosis,
    DiagnosisResult,
    Escalation,
    FeedCursor,
    FeedItem,
    HistoryEntry,
    Journal,
    ModelEffort,
    NewEscalation,
    NewJournal,
    NewUpdate,
    Photo,
    PhotoKind,
    UpdateRecord,
)
from app.service.plant_profile_model import PlantProfile


class JournalRepository(Protocol):
    def add(self, journal: NewJournal) -> bool:
        """Store the journal; False when the order already has one (a repeated event)."""
        ...

    def get_owned(self, journal_id: uuid.UUID, user_id: uuid.UUID) -> Journal | None: ...

    def page_for_user(
        self, user_id: uuid.UUID, limit: int, before: FeedCursor | None
    ) -> list[Journal]:
        """Newest first; with `before`, only the journals strictly older than the cursor."""
        ...

    def set_planted_on(
        self, journal_id: uuid.UUID, user_id: uuid.UUID, planted_on: date
    ) -> Journal | None:
        """None when the user has no such journal."""
        ...


class UpdateRepository(Protocol):
    def add(self, update: NewUpdate) -> bool:
        """Store the update; False when its id already exists (a retried request)."""
        ...

    def item(self, update_id: uuid.UUID) -> FeedItem | None:
        """The update with its diagnosis and latest escalation, as the feed shows it."""
        ...

    def get_owned(self, update_id: uuid.UUID, user_id: uuid.UUID) -> UpdateRecord | None:
        """The update of a journal that belongs to the user."""
        ...

    def earlier_in_journal(self, update: UpdateRecord, limit: int) -> list[UpdateRecord]:
        """The journal's updates created before `update`, newest first, at most `limit`.

        Raises Unavailable when the database cannot be reached.
        """
        ...

    def feed(self, journal_id: uuid.UUID, limit: int, before: FeedCursor | None) -> list[FeedItem]:
        """Newest first; with `before`, only the items strictly older than the cursor."""
        ...


class DiagnosisRepository(Protocol):
    def add_pending(self, update_id: uuid.UUID, ai_reservation_id: uuid.UUID) -> bool:
        """Create the diagnosis in `diagnosis_pending`; False when the update already has one."""
        ...

    def get(self, update_id: uuid.UUID) -> Diagnosis | None: ...

    def claim_first_attempt(
        self, update_id: uuid.UUID, reservation_id: uuid.UUID, effort: ModelEffort
    ) -> bool:
        """Set the effort of a pending diagnosis nobody has started; False when it was taken."""
        ...

    def claim_retry(
        self,
        update_id: uuid.UUID,
        old_reservation_id: uuid.UUID,
        new_reservation_id: uuid.UUID,
        effort: ModelEffort,
    ) -> bool:
        """Start a new attempt on a pending or degraded diagnosis that still holds the old id."""
        ...

    def answer_clarification(self, update_id: uuid.UUID, answer: str) -> bool:
        """`awaiting_clarification` to `diagnosis_pending`; False when no answer is awaited."""
        ...

    def record_result(
        self,
        update_id: uuid.UUID,
        reservation_id: uuid.UUID,
        result: DiagnosisResult,
        watering: dict[str, Any] | None = None,
    ) -> bool:
        """Store the result, its candidates and the watering assessment of the attempt.

        False when another attempt owns the diagnosis.
        """
        ...

    def mark_degraded(
        self,
        update_id: uuid.UUID,
        reservation_id: uuid.UUID,
        recommendation: str,
        watering: dict[str, Any] | None = None,
    ) -> bool:
        """Finish the attempt with a fallback recommendation; False when it lost the diagnosis."""
        ...

    def decline_escalation(self, update_id: uuid.UUID) -> bool:
        """Record that the user declined the offered expert; False when none is on offer."""
        ...


class PhotoRepository(Protocol):
    def add(self, update_id: uuid.UUID, kind: PhotoKind, storage_key: str) -> bool:
        """False when the update already has a photo of this kind; the stored key is kept."""
        ...

    def remove(self, update_id: uuid.UUID, kind: PhotoKind) -> None:
        """Drop the confirmed photo of this kind, if any."""
        ...

    def list_for_update(self, update_id: uuid.UUID) -> list[Photo]: ...


class EscalationRepository(Protocol):
    def add(self, escalation: NewEscalation) -> bool:
        """Store the escalation; False when the update already has a non-cancelled one."""
        ...

    def get(self, escalation_id: uuid.UUID) -> Escalation | None: ...

    def get_active(self, update_id: uuid.UUID) -> Escalation | None:
        """The update's escalation that is not cancelled."""
        ...

    def latest(self, update_id: uuid.UUID) -> Escalation | None: ...


class EscalationDeliveryRepository(Protocol):
    """What the escalation repeater and the event builder read and change."""

    def claim_due(self, grace: timedelta, ttl: timedelta, limit: int) -> list[Escalation]:
        """Lock `requested` escalations older than `grace` and younger than `ttl`, oldest first.

        Rows another worker has locked are skipped; the locks last until the unit ends.
        """
        ...

    def claim_expired(self, ttl: timedelta, limit: int) -> list[Escalation]:
        """Lock `requested` escalations that reached `ttl`, oldest first, skipping locked rows."""
        ...

    def cancel_requested(self, escalation_id: uuid.UUID) -> bool:
        """`requested` to `cancelled`; False when a ticket event moved it first."""
        ...

    def history(self, journal_id: uuid.UUID, before: datetime, limit: int) -> list[HistoryEntry]:
        """The journal's updates created before `before`, newest first."""
        ...


class TicketEventRepository(Protocol):
    """Each method sets `ticket_id` and moves the escalation only from the states its event may
    follow, and only when the escalation has no other ticket; False means a duplicate or late event.
    """

    def mark_ticket_open(self, escalation_id: uuid.UUID, ticket_id: uuid.UUID) -> bool: ...

    def mark_answered(
        self,
        escalation_id: uuid.UUID,
        ticket_id: uuid.UUID,
        answer_text: str,
        answered_at: datetime,
    ) -> bool: ...

    def mark_cancelled(self, escalation_id: uuid.UUID, ticket_id: uuid.UUID) -> bool: ...


class KnowledgeRepository(Protocol):
    def sync(self, document: DocumentDraft) -> SyncResult:
        """Create the document, replace its sections when its content changed, or do nothing."""
        ...

    def slugs_with_prefix(self, prefix: str) -> list[str]:
        """Slugs of the stored documents that start with `prefix`, sorted."""
        ...

    def content_hashes(self, slugs: Collection[str]) -> dict[str, str]:
        """The stored content hash of each of the slugs that exist."""
        ...

    def search(
        self, question: str, species: str, limit: int, min_rank: float = 0.0
    ) -> list[RetrievedSection]:
        """Sections matching the question, best first, at most `limit`.

        Only sections of the species (case-insensitive) and general ones are searched; a match
        ranked below `min_rank` is ignored. When fewer than `limit` match, the species' own
        sections fill the rest in document order.
        """
        ...


class KnowledgeRetriever(Protocol):
    def search(self, question: str, species: str, limit: int) -> list[RetrievedSection]:
        """Sections relevant to the question, best first, at most `limit`.

        Only sections of the species (case-insensitive) and general ones are searched; weak
        matches are left out, so an unrelated question finds nothing. Raises Unavailable when
        the knowledge base cannot answer.
        """
        ...


class PlantProfileRepository(Protocol):
    def sync_profile(self, profile: PlantProfile) -> SyncResult:
        """Create the profile, replace it when its content changed, or do nothing.

        `imported_on` is stored only when the profile is created or replaced.
        """
        ...

    def content_hashes(self, slugs: Collection[str]) -> dict[str, str]:
        """The stored content hash of each of the slugs that exist."""
        ...

    def get(self, slug: str) -> PlantProfile | None: ...

    def get_by_species(self, species: str) -> PlantProfile | None:
        """The profile of the species, matched ignoring case; None when there is none.

        Raises Unavailable when the database cannot be reached.
        """
        ...


class ChatTurnRepository(Protocol):
    def add(self, turn: NewChatTurn) -> bool:
        """Store the turn with its citations; False when its id exists (a retried request)."""
        ...

    def get(self, turn_id: uuid.UUID) -> ChatTurn | None: ...

    def page(self, journal_id: uuid.UUID, limit: int, before: FeedCursor | None) -> list[ChatTurn]:
        """Newest first; with `before`, only the turns strictly older than the cursor."""
        ...


class UnitOfWork(Protocol):
    """One business action in one transaction: leaving the block without commit rolls back."""

    journals: JournalRepository
    updates: UpdateRepository
    diagnoses: DiagnosisRepository
    photos: PhotoRepository
    escalations: EscalationRepository
    escalation_delivery: EscalationDeliveryRepository
    ticket_events: TicketEventRepository
    knowledge: KnowledgeRepository
    plant_profiles: PlantProfileRepository
    chat_turns: ChatTurnRepository

    def __enter__(self) -> Self: ...

    def __exit__(self, *exc_info: object) -> None: ...

    def commit(self) -> None: ...
