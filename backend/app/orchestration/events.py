"""Transport-independent canonical event emission with deduplication and failure recording."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.orchestration.ports import EventSink
from app.schemas.agent import SafeAgentError
from app.schemas.common import DebatePhase, ExecutionStatus, new_id, stable_digest, utc_now
from app.schemas.events import DebateEvent
from app.schemas.orchestration import AgentFailureRecord, OrchestrationPhase

logger = logging.getLogger(__name__)


class EventEmitter:
    """Publishes canonical DebateEvent envelopes once per logical event identity."""

    def __init__(
        self,
        sink: EventSink,
        *,
        session_id: str,
        attempt: int,
        environment_revision: int,
        initial_emitted_ids: list[str] | None = None,
        max_retries: int = 2,
    ) -> None:
        self._sink = sink
        self.session_id = session_id
        self.attempt = attempt
        self.environment_revision = environment_revision
        self._emitted_ids: set[str] = set(initial_emitted_ids or [])
        self.newly_emitted_ids: list[str] = []
        self.publish_failures: list[AgentFailureRecord] = []
        self._max_retries = max_retries
        self._lock = asyncio.Lock()

    def build_event_id(
        self,
        *,
        event_type: str,
        round_num: int,
        phase: str,
        logical_key: str,
    ) -> str:
        """Compute deterministic logical event_id for deduplication across retries."""
        digest = stable_digest(
            self.session_id,
            self.attempt,
            self.environment_revision,
            round_num,
            phase,
            event_type,
            logical_key,
            length=16,
        )
        return f"evt_{digest}"

    async def emit(
        self,
        *,
        event_type: str,
        round_num: int,
        phase: DebatePhase | OrchestrationPhase | str,
        logical_key: str,
        payload: dict[str, Any],
        agent_id: str | None = None,
    ) -> bool:
        """
        Publish an event if not already emitted for this session attempt.

        Returns True if published (or deduplicated), False on failure.
        Failures are recorded explicitly without losing canonical graph state.
        """
        phase_str = phase.value if hasattr(phase, "value") else str(phase)
        event_id = self.build_event_id(
            event_type=event_type,
            round_num=round_num,
            phase=phase_str,
            logical_key=logical_key,
        )

        async with self._lock:
            if event_id in self._emitted_ids:
                return True

            envelope = DebateEvent(
                v=1,
                event_id=event_id,
                session_id=self.session_id,
                attempt=self.attempt,
                environment_revision=self.environment_revision,
                type=event_type,
                timestamp=utc_now(),
                round=round_num,
                agent_id=agent_id,
                payload=payload,
            )

            last_exc: Exception | None = None
            for attempt_idx in range(self._max_retries + 1):
                try:
                    await self._sink.publish(envelope)
                    self._emitted_ids.add(event_id)
                    self.newly_emitted_ids.append(event_id)
                    return True
                except Exception as exc:
                    last_exc = exc
                    if attempt_idx < self._max_retries:
                        await asyncio.sleep(0.01 * (attempt_idx + 1))

            safe_error = SafeAgentError(
                code="EVENT_PUBLISH_FAILED",
                message=f"Failed to publish event '{event_type}' ({type(last_exc).__name__}).",
                retryable=True,
                details={"eventId": event_id, "eventType": event_type},
            )
            logger.warning(
                "Event publish failed for session=%s event=%s type=%s err=%s",
                self.session_id,
                event_id,
                event_type,
                type(last_exc).__name__,
            )
            self._emitted_ids.add(event_id)
            self.newly_emitted_ids.append(event_id)
            self.publish_failures.append(
                AgentFailureRecord(
                    failure_id=new_id("fail"),
                    operation_id=event_id,
                    agent_id=agent_id or "orchestrator",
                    phase=OrchestrationPhase(phase_str)
                    if phase_str in OrchestrationPhase._value2member_map_
                    else OrchestrationPhase.FINALIZE,
                    round_number=round_num,
                    code=safe_error.code,
                    message=safe_error.message,
                    outcome=ExecutionStatus.PROVIDER_ERROR,
                )
            )
            return False
