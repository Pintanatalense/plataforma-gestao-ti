"""Desligamento operacional (Repository)."""

import uuid
from collections.abc import Sequence

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.assets.models import Asset
from app.identity.models import Permission, Role, UserAccount
from app.offboarding.models import OffboardingProcess, OffboardingTask, ProcessStatus


class OffboardingRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, process_id: uuid.UUID, *, lock: bool = False) -> OffboardingProcess | None:
        stmt = select(OffboardingProcess).where(OffboardingProcess.id == process_id)
        if lock:  # uma alteração por vez em cada processo; relê o que outra transação acabou de gravar
            stmt = stmt.with_for_update(of=OffboardingProcess).execution_options(populate_existing=True)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def open_for(self, employee_id: uuid.UUID) -> OffboardingProcess | None:
        stmt = select(OffboardingProcess).where(
            OffboardingProcess.employee_id == employee_id, OffboardingProcess.status == ProcessStatus.OPEN.value
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_processes(
        self, *, status: str | None, employee_id: uuid.UUID | None, exclude_employee_id: uuid.UUID | None,
        limit: int, offset: int,
    ) -> tuple[Sequence[OffboardingProcess], int]:
        conditions = []
        if status:
            conditions.append(OffboardingProcess.status == status)
        if employee_id:
            conditions.append(OffboardingProcess.employee_id == employee_id)
        if exclude_employee_id:
            conditions.append(OffboardingProcess.employee_id != exclude_employee_id)
        total = await self.session.scalar(select(func.count()).select_from(OffboardingProcess).where(*conditions)) or 0
        stmt = (
            select(OffboardingProcess)
            .where(*conditions)
            # abertos primeiro pela data prevista (sem data por último); depois os mais recentes
            .order_by(
                (OffboardingProcess.status != ProcessStatus.OPEN.value),
                OffboardingProcess.planned_date.is_(None), OffboardingProcess.planned_date,
                OffboardingProcess.created_at.desc(), OffboardingProcess.id,
            )
            .limit(limit)
            .offset(offset)
        )
        return (await self.session.execute(stmt)).scalars().all(), total

    async def add(self, row: OffboardingProcess | OffboardingTask) -> None:
        self.session.add(row)
        await self.session.flush()

    async def asset_counts(self, employee_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        stmt = (
            select(Asset.employee_id, func.count())
            .where(Asset.employee_id.in_(employee_ids), Asset.is_active.is_(True))
            .group_by(Asset.employee_id)
        )
        return {employee_id: total for employee_id, total in (await self.session.execute(stmt)).all()}

    async def accounts_of(self, employee_ids: list[uuid.UUID]) -> dict[uuid.UUID, bool]:
        """Colaboradores com conta e se ela está aberta."""
        stmt = select(UserAccount.employee_id, UserAccount.is_active).where(UserAccount.employee_id.in_(employee_ids))
        return {employee_id: active for employee_id, active in (await self.session.execute(stmt)).all()}

    async def eligible_users(self, permission: str) -> Sequence[UserAccount]:
        """Contas ativas que podem conduzir desligamentos: administradores e quem tem a permissão por perfil."""
        with_permission = (
            select(UserAccount.id).join(UserAccount.roles).join(Role.permissions).where(Permission.code == permission)
        )
        stmt = (
            select(UserAccount)
            .options(selectinload(UserAccount.employee))
            .where(
                UserAccount.is_active.is_(True),
                or_(UserAccount.is_admin.is_(True), UserAccount.id.in_(with_permission)),
            )
            .order_by(UserAccount.email)
        )
        return (await self.session.execute(stmt)).scalars().all()
