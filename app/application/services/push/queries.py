"""Read side of push events (admin debug API)."""

import uuid
from collections import defaultdict

from app.application.dto.push_events import PushEventResponse
from app.application.mappers import push_event_response
from app.application.ports import UnitOfWork
from app.domain.models import PushEventTarget


class PushEventQueryService:
    async def list_events(
        self,
        uow: UnitOfWork,
        *,
        repo: str | None = None,
        service_id: uuid.UUID | None = None,
        target_status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[PushEventResponse]:
        events = await uow.push_events.search(
            repo=repo,
            service_id=service_id,
            target_status=target_status,
            limit=limit,
            offset=offset,
        )
        if not events:
            return []

        by_event: defaultdict[uuid.UUID, list[PushEventTarget]] = defaultdict(list)
        for target in await uow.push_events.targets_for([event.id for event in events]):
            by_event[target.push_event_id].append(target)
        return [push_event_response(event, by_event.get(event.id, [])) for event in events]
