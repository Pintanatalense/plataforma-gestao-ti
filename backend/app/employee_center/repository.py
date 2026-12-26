"""Central do Colaborador (Repository): consultas de leitura sobre os módulos donos dos dados."""

import uuid
from collections.abc import Sequence

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, joinedload, noload, selectinload

from app.assets.models import Asset
from app.core.access import AccessContext
from app.identity.models import UserAccount
from app.movements.models import AssetMovement
from app.organization.models import Employee
from app.service_desk.models import Ticket


class EmployeeCenterRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def account_of(self, employee_id: uuid.UUID) -> UserAccount | None:
        return (
            await self.session.execute(select(UserAccount).where(UserAccount.employee_id == employee_id))
        ).scalar_one_or_none()

    async def count_subordinates(self, employee_id: uuid.UUID) -> int:
        return await self.session.scalar(
            select(func.count()).select_from(Employee).where(
                Employee.manager_id == employee_id, Employee.is_active.is_(True)
            )
        ) or 0

    async def assets_of(self, employee_id: uuid.UUID) -> Sequence[Asset]:
        stmt = (
            select(Asset)
            .options(selectinload(Asset.category))
            .where(Asset.employee_id == employee_id, Asset.is_active.is_(True))
            .order_by(Asset.name, Asset.tag)
        )
        return (await self.session.execute(stmt)).scalars().all()

    async def movements_of(
        self, employee_id: uuid.UUID, *, newest_first: bool = False, limit: int | None = None, offset: int = 0
    ) -> Sequence[AssetMovement]:
        order = (
            (AssetMovement.created_at.desc(), AssetMovement.id) if newest_first
            else (AssetMovement.created_at, AssetMovement.id)
        )
        stmt = (
            select(AssetMovement)
            .options(
                joinedload(AssetMovement.asset).joinedload(Asset.category),
                joinedload(AssetMovement.from_employee),
                joinedload(AssetMovement.to_employee),
                joinedload(AssetMovement.author).joinedload(UserAccount.employee),
            )
            .where(self._involves(employee_id))
            .order_by(*order)
            .offset(offset)
        )
        if limit is not None:
            stmt = stmt.limit(limit)
        return (await self.session.execute(stmt)).scalars().all()

    async def count_movements(self, employee_id: uuid.UUID) -> int:
        return await self.session.scalar(
            select(func.count()).select_from(AssetMovement).where(self._involves(employee_id))
        ) or 0

    @staticmethod
    def _involves(employee_id: uuid.UUID):
        return or_(AssetMovement.from_employee_id == employee_id, AssetMovement.to_employee_id == employee_id)

    async def tickets_of(
        self, employee_id: uuid.UUID, access: AccessContext, *, include_equipment: bool, limit: int, offset: int
    ) -> tuple[Sequence[Ticket], int]:
        """
        Chamados pedidos pela pessoa e, para quem vê ativos, os que movimentaram equipamento dela. Sempre dentro do
        que quem pede já pode abrir: mesma regra de ``app.service_desk.access.evaluate_ticket_access``, em SQL.
        """
        related = [Ticket.requester_id == employee_id]
        if include_equipment:
            related.append(Ticket.id.in_(
                select(AssetMovement.ticket_id).where(
                    AssetMovement.ticket_id.is_not(None), self._involves(employee_id)
                )
            ))
        conditions = [or_(*related)]
        if not access.can_read_all:
            conditions.append(self._visible_to(access))
        total = await self.session.scalar(select(func.count()).select_from(Ticket).where(*conditions)) or 0
        stmt = (
            select(Ticket)
            .options(
                selectinload(Ticket.category), noload(Ticket.interactions), noload(Ticket.materials),
                noload(Ticket.requester), noload(Ticket.assignee), noload(Ticket.created_by),
            )
            .where(*conditions)
            .order_by(Ticket.created_at.desc(), Ticket.id)
            .limit(limit)
            .offset(offset)
        )
        return (await self.session.execute(stmt)).scalars().all(), total

    @staticmethod
    def _visible_to(access: AccessContext):
        parent = aliased(Ticket)
        visible = [
            Ticket.created_by_user_id == access.user_id,
            Ticket.parent_ticket_id.in_(select(parent.id).where(parent.created_by_user_id == access.user_id)),
        ]
        if access.employee_id is not None:
            visible.append(Ticket.requester_id == access.employee_id)
        if access.is_technician:
            visible.append(Ticket.assignee_id == access.user_id)
            if access.sector_id is not None:
                visible.append(Ticket.responsible_sector_id == access.sector_id)
        return or_(*visible)
