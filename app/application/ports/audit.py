"""Audit port. Delivery is best-effort: publishers must never fail the use case."""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class AuditEvent:
    action: str
    actor_id: str
    target_type: str
    target_id: uuid.UUID | str
    target_label: str
    payload: Mapping[str, Any] = field(default_factory=dict)


class AuditPublisher(Protocol):
    async def publish(self, event: AuditEvent) -> None: ...
