"""
Central do Colaborador (Services): a ficha individual (ADR-028, Entrega 2).

Só leitura. A ficha é composta na hora a partir dos módulos donos dos dados (organização, contas, ativos, movimentações
e chamados); cada parte respeita a permissão do módulo de origem.
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.assets.models import Asset
from app.core.access import AccessContext
from app.employee_center.custody import RESERVED, Custody, custody_periods, direction
from app.employee_center.repository import EmployeeCenterRepository
from app.employee_center.schemas import (
    AccountRef,
    CustodyOut,
    EmployeeAssets,
    EmployeeMovementOut,
    EmployeeRecord,
    EmployeeTicketOut,
    PersonRef,
    Sections,
)
from app.movements.models import AssetMovement
from app.organization.schemas import EmployeeOut
from app.organization.services import OrganizationService


class EmployeeCenterService:
    def __init__(self, session: AsyncSession):
        self.repo = EmployeeCenterRepository(session)
        self.organization = OrganizationService(session)

    async def get_record(self, employee_id: uuid.UUID, access: AccessContext) -> EmployeeRecord:
        employee = await self.organization.get_employee(employee_id, include_inactive=True)
        sections = Sections(account=access.has("identity.users.read"), assets=access.has("assets.read"))
        manager = (
            await self.organization.get_employee(employee.manager_id, include_inactive=True)
            if employee.manager_id else None
        )
        record = EmployeeRecord(
            employee=EmployeeOut.model_validate(employee),
            manager=PersonRef.model_validate(manager) if manager else None,
            subordinates_count=await self.repo.count_subordinates(employee_id),
            sections=sections,
        )
        if sections.account and (account := await self.repo.account_of(employee_id)):
            record.account = AccountRef(id=account.id, email=account.email, is_active=account.is_active)
        if sections.assets:
            assets = await self.repo.assets_of(employee_id)
            record.assets_reserved = sum(a.status == RESERVED for a in assets)
            record.assets_in_custody = len(assets) - record.assets_reserved
        return record

    async def get_assets(self, employee_id: uuid.UUID) -> EmployeeAssets:
        await self.organization.get_employee(employee_id, include_inactive=True)
        periods = custody_periods(await self.repo.movements_of(employee_id), employee_id)
        open_periods = {p.asset_id: p for p in periods if p.end is None}
        # A posse atual é a do ativo; o movimento só acrescenta desde quando e por qual chamado.
        current, reserved = [], []
        for asset in await self.repo.assets_of(employee_id):
            if asset.status == RESERVED:
                reserved.append(self._custody(asset, None))
            else:
                current.append(self._custody(asset, open_periods.get(asset.id)))
        returned = [self._custody(p.end.asset, p) for p in reversed(periods) if p.end is not None]
        returned.sort(key=lambda item: item.returned_at, reverse=True)
        return EmployeeAssets(current=current, reserved=reserved, returned=returned)

    @staticmethod
    def _custody(asset: Asset, period: Custody | None) -> CustodyOut:
        start, end = (period.start, period.end) if period else (None, None)
        return CustodyOut(
            asset_id=asset.id, tag=asset.tag, name=asset.name, serial_number=asset.serial_number,
            category=asset.category.name if asset.category else None, status=asset.status,
            received_at=start.created_at if start else None, received_ticket_id=start.ticket_id if start else None,
            returned_at=end.created_at if end else None, returned_ticket_id=end.ticket_id if end else None,
            ended_by=end.movement_type if end else None, condition=end.condition if end else None,
        )

    async def list_movements(
        self, employee_id: uuid.UUID, *, limit: int, offset: int
    ) -> tuple[list[EmployeeMovementOut], int]:
        await self.organization.get_employee(employee_id, include_inactive=True)
        rows = await self.repo.movements_of(employee_id, newest_first=True, limit=limit, offset=offset)
        return [self._movement(m, employee_id) for m in rows], await self.repo.count_movements(employee_id)

    @staticmethod
    def _movement(m: AssetMovement, employee_id: uuid.UUID) -> EmployeeMovementOut:
        author = m.author
        return EmployeeMovementOut(
            id=m.id, created_at=m.created_at, movement_type=m.movement_type, direction=direction(m, employee_id),
            asset_id=m.asset_id, asset_tag=m.asset.tag, asset_name=m.asset.name,
            from_employee=m.from_employee.name if m.from_employee else None,
            to_employee=m.to_employee.name if m.to_employee else None,
            status_from=m.status_from, status_to=m.status_to, ticket_id=m.ticket_id, notes=m.notes,
            condition=m.condition,
            author=(author.employee.name if author.employee else author.email) if author else None,
        )

    async def list_tickets(
        self, employee_id: uuid.UUID, access: AccessContext, *, limit: int, offset: int
    ) -> tuple[list[EmployeeTicketOut], int]:
        await self.organization.get_employee(employee_id, include_inactive=True)
        rows, total = await self.repo.tickets_of(
            employee_id, access, include_equipment=access.has("assets.read"), limit=limit, offset=offset
        )
        return [
            EmployeeTicketOut(
                id=t.id, title=t.title, status=t.status, priority=t.priority,
                category=t.category.name if t.category else None, created_at=t.created_at,
                relation="requester" if t.requester_id == employee_id else "equipment",
            )
            for t in rows
        ], total
