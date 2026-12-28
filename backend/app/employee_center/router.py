"""
Central do Colaborador (Router).

Toda rota exige ver colaboradores; equipamentos e movimentações exigem também ver patrimônio. Os chamados saem filtrados
pelo que quem pede já pode abrir no Service Desk, sem indicar que existem outros.
"""

import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import AccessContext
from app.core.dependencies import get_access_context, require_permission
from app.database import get_db
from app.employee_center.schemas import EmployeeAssets, EmployeeMovementOut, EmployeeRecord, EmployeeTicketOut
from app.employee_center.services import EmployeeCenterService

router = APIRouter(
    prefix="/organization/employees/{employee_id}", tags=["Central do Colaborador"],
)

_READ_EMPLOYEE = Depends(require_permission("organization.employees.read"))
_READ_ASSETS = Depends(require_permission("assets.read"))


def get_service(db: AsyncSession = Depends(get_db)) -> EmployeeCenterService:
    return EmployeeCenterService(db)


@router.get("/record", response_model=EmployeeRecord, dependencies=[_READ_EMPLOYEE], summary="Ficha do colaborador")
async def get_record(
    employee_id: uuid.UUID,
    access: AccessContext = Depends(get_access_context),
    service: EmployeeCenterService = Depends(get_service),
):
    return await service.get_record(employee_id, access)


@router.get(
    "/assets", response_model=EmployeeAssets, dependencies=[_READ_EMPLOYEE, _READ_ASSETS],
    summary="Equipamentos com o colaborador, reservados para ele e já devolvidos",
)
async def get_assets(employee_id: uuid.UUID, service: EmployeeCenterService = Depends(get_service)):
    return await service.get_assets(employee_id)


@router.get(
    "/movements", response_model=list[EmployeeMovementOut], dependencies=[_READ_EMPLOYEE, _READ_ASSETS],
    summary="Movimentações de equipamentos do colaborador (total em X-Total-Count)",
)
async def list_movements(
    employee_id: uuid.UUID,
    response: Response,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    service: EmployeeCenterService = Depends(get_service),
):
    rows, total = await service.list_movements(employee_id, limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(total)
    return rows


@router.get(
    "/tickets", response_model=list[EmployeeTicketOut], dependencies=[_READ_EMPLOYEE],
    summary="Chamados do colaborador que quem pede pode ver (total em X-Total-Count)",
)
async def list_tickets(
    employee_id: uuid.UUID,
    response: Response,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    access: AccessContext = Depends(get_access_context),
    service: EmployeeCenterService = Depends(get_service),
):
    rows, total = await service.list_tickets(employee_id, access, limit=limit, offset=offset)
    response.headers["X-Total-Count"] = str(total)
    return rows
