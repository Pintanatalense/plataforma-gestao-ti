"""Desligamento operacional (Router). Toda rota exige a permissão própria; ver ``services`` para a confidencialidade."""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import AccessContext
from app.core.dependencies import get_access_context, get_token_payload, require_permission
from app.database import get_db
from app.identity.services import Actor
from app.offboarding.schemas import (
    HistoryEntry,
    ProcessCancel,
    ProcessCreate,
    ProcessOut,
    ProcessSummary,
    ProcessUpdate,
    TaskCreate,
    TaskUpdate,
    UserRef,
)
from app.offboarding.services import MANAGE, OffboardingService

router = APIRouter(prefix="/offboardings", tags=["Desligamento"])

_MANAGE = [Depends(require_permission(MANAGE))]


def get_service(
    db: AsyncSession = Depends(get_db), access: AccessContext = Depends(get_access_context)
) -> OffboardingService:
    return OffboardingService(db, access)


@router.get("", response_model=list[ProcessSummary], dependencies=_MANAGE, summary="Processos de desligamento")
async def list_processes(
    response: Response,
    status: Literal["OPEN", "COMPLETED", "CANCELED"] | None = None,
    employee_id: uuid.UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    service: OffboardingService = Depends(get_service),
):
    """Abertos primeiro, pela data prevista. O total vem em `X-Total-Count`."""
    rows, total = await service.list_processes(status=status, employee_id=employee_id, limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(total)
    return rows


@router.post(
    "", response_model=ProcessOut, status_code=status.HTTP_201_CREATED, dependencies=_MANAGE,
    summary="Abre o acompanhamento (não desliga ninguém)",
)
async def open_process(schema: ProcessCreate, service: OffboardingService = Depends(get_service)):
    return await service.open(schema)


@router.get("/responsibles", response_model=list[UserRef], dependencies=_MANAGE, summary="Quem pode ser responsável")
async def list_responsibles(service: OffboardingService = Depends(get_service)):
    return await service.responsibles()


@router.get("/{process_id}", response_model=ProcessOut, dependencies=_MANAGE)
async def get_process(process_id: uuid.UUID, service: OffboardingService = Depends(get_service)):
    return await service.get(process_id)


@router.patch("/{process_id}", response_model=ProcessOut, dependencies=_MANAGE)
async def update_process(
    process_id: uuid.UUID, schema: ProcessUpdate, service: OffboardingService = Depends(get_service)
):
    return await service.update(process_id, schema)


@router.get("/{process_id}/history", response_model=list[HistoryEntry], dependencies=_MANAGE)
async def get_history(process_id: uuid.UUID, service: OffboardingService = Depends(get_service)):
    return await service.history(process_id)


@router.post(
    "/{process_id}/tasks", response_model=ProcessOut, status_code=status.HTTP_201_CREATED, dependencies=_MANAGE
)
async def add_task(process_id: uuid.UUID, schema: TaskCreate, service: OffboardingService = Depends(get_service)):
    return await service.add_task(process_id, schema)


@router.patch("/{process_id}/tasks/{task_id}", response_model=ProcessOut, dependencies=_MANAGE)
async def update_task(
    process_id: uuid.UUID, task_id: uuid.UUID, schema: TaskUpdate, service: OffboardingService = Depends(get_service)
):
    return await service.update_task(process_id, task_id, schema)


@router.post(
    "/{process_id}/execute", response_model=ProcessOut, dependencies=_MANAGE,
    summary="Desliga o colaborador e encerra a conta local agora",
)
async def execute(
    process_id: uuid.UUID,
    payload: dict = Depends(get_token_payload),
    service: OffboardingService = Depends(get_service),
):
    return await service.execute(process_id, Actor.from_payload(payload))


@router.post(
    "/{process_id}/complete", response_model=ProcessOut, dependencies=_MANAGE, summary="Conclui, se não houver pendência"
)
async def complete(process_id: uuid.UUID, service: OffboardingService = Depends(get_service)):
    return await service.complete(process_id)


@router.post("/{process_id}/cancel", response_model=ProcessOut, dependencies=_MANAGE, summary="Cancela o acompanhamento")
async def cancel(process_id: uuid.UUID, schema: ProcessCancel, service: OffboardingService = Depends(get_service)):
    return await service.cancel(process_id, schema.reason)
