"""
MOD-02 — Organização (Repository)

Centraliza as queries no banco de dados para Company, Unit, Sector e Employee.
"""

import uuid
from dataclasses import dataclass
from typing import Sequence

from sqlalchemy import and_, func, not_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.organization.models import Company, Employee, Sector, Unit


# Mesma regra de ``Employee.is_offboarded``, em SQL.
OFFBOARDED = or_(Employee.is_active.is_(False), Employee.deleted_at.is_not(None), Employee.status == "DESLIGADO")


@dataclass(frozen=True)
class EmployeeFilters:
    unit_id: uuid.UUID | None = None
    sector_id: uuid.UUID | None = None
    manager_id: uuid.UUID | None = None
    status: str | None = None
    include_inactive: bool = True
    q: str | None = None
    # A busca só alcança patrimônio/série e login para quem pode ver esses dados (decidido no router).
    search_assets: bool = False
    search_login: bool = False
    limit: int | None = None
    offset: int = 0

    def conditions(self) -> list:
        found: list = []
        if not self.include_inactive:
            found.append(Employee.is_active.is_(True))
        if self.unit_id:
            found.append(Employee.unit_id == self.unit_id)
        if self.sector_id:
            found.append(Employee.sector_id == self.sector_id)
        if self.manager_id:
            found.append(Employee.manager_id == self.manager_id)
        if self.status == "DESLIGADO":
            found.append(OFFBOARDED)
        elif self.status:
            found.append(and_(Employee.status == self.status, not_(OFFBOARDED)))
        # cada palavra precisa aparecer em algum campo: "silva financeiro" não exige a ordem do cadastro
        for word in (self.q or "").split():
            found.append(self._matches(word))
        return found

    def _matches(self, word: str):
        # texto literal: % e _ digitados não viram curinga
        pattern = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

        def like(column):
            return column.ilike(pattern, escape="\\")

        options = [
            like(column)
            for column in (
                Employee.name, Employee.registration_number, Employee.position, Employee.corporate_email,
                Employee.extension,
            )
        ]
        if self.search_assets:
            from app.assets.models import Asset

            options.append(Employee.id.in_(
                select(Asset.employee_id).where(
                    Asset.employee_id.is_not(None), Asset.is_active.is_(True),
                    or_(like(Asset.tag), like(Asset.serial_number)),
                )
            ))
        if self.search_login:
            from app.identity.models import UserAccount

            options.append(Employee.id.in_(
                select(UserAccount.employee_id).where(UserAccount.employee_id.is_not(None), like(UserAccount.email))
            ))
        return or_(*options)


class OrganizationRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    # ==========================================================================
    # Company
    # ==========================================================================

    async def get_company(self) -> Company | None:
        """Retorna a única empresa cadastrada."""
        # ORDER BY: com mais de uma linha (ex.: seed de demonstração sobre base já inicializada) o LIMIT 1 solto
        # devolvia linhas diferentes entre chamadas e a leitura/edição da empresa "pulava" de registro
        stmt = select(Company).where(Company.is_active.is_(True)).order_by(Company.created_at, Company.id).limit(1)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def create_company(self, company: Company) -> Company:
        self.session.add(company)
        await self.session.flush()
        return company

    async def update_company(self, company: Company) -> Company:
        # self.session.add(company)  # já está na session se foi fetched
        await self.session.flush()
        return company

    # ==========================================================================
    # Unit
    # ==========================================================================

    async def get_unit(self, unit_id: uuid.UUID, include_inactive: bool = False) -> Unit | None:
        stmt = select(Unit).where(Unit.id == unit_id)
        if not include_inactive:
            stmt = stmt.where(Unit.is_active.is_(True))
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_unit_by_code(self, code: str) -> Unit | None:
        # Sem filtro de is_active: a constraint UNIQUE vale para registros inativos também
        stmt = select(Unit).where(Unit.code == code)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_units(self, include_inactive: bool = True) -> Sequence[Unit]:
        stmt = select(Unit)
        if not include_inactive:
            stmt = stmt.where(Unit.is_active.is_(True))
        stmt = stmt.order_by(Unit.name)
        result = await self.session.execute(stmt)
        return result.scalars().all()

    async def create_unit(self, unit: Unit) -> Unit:
        self.session.add(unit)
        await self.session.flush()
        return unit

    async def update_unit(self, unit: Unit) -> Unit:
        await self.session.flush()
        return unit

    # ==========================================================================
    # Sector
    # ==========================================================================

    async def get_sector(self, sector_id: uuid.UUID, include_inactive: bool = False) -> Sector | None:
        stmt = select(Sector).options(selectinload(Sector.unit)).where(Sector.id == sector_id)
        if not include_inactive:
            stmt = stmt.where(Sector.is_active.is_(True))
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_sector_by_code(self, code: str) -> Sector | None:
        stmt = select(Sector).where(Sector.code == code)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_sectors(self, unit_id: uuid.UUID | None = None, include_inactive: bool = True) -> Sequence[Sector]:
        stmt = select(Sector).options(selectinload(Sector.unit))
        if not include_inactive:
            stmt = stmt.where(Sector.is_active.is_(True))
        if unit_id:
            stmt = stmt.where(Sector.unit_id == unit_id)
        stmt = stmt.order_by(Sector.name)
        result = await self.session.execute(stmt)
        return result.scalars().all()

    async def create_sector(self, sector: Sector) -> Sector:
        self.session.add(sector)
        await self.session.flush()
        return sector

    async def update_sector(self, sector: Sector) -> Sector:
        await self.session.flush()
        return sector

    # ==========================================================================
    # Employee
    # ==========================================================================

    async def get_employee(self, employee_id: uuid.UUID, include_inactive: bool = False) -> Employee | None:
        stmt = select(Employee).options(
            selectinload(Employee.sector).selectinload(Sector.unit)
        ).where(Employee.id == employee_id)
        if not include_inactive:
            stmt = stmt.where(Employee.is_active.is_(True))
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def lock_employee(self, employee_id: uuid.UUID) -> Employee | None:
        """Colaborador travado até o fim da transação e relido do banco (desligamento, reativação e vínculo de conta)."""
        stmt = select(Employee).options(
            selectinload(Employee.sector).selectinload(Sector.unit)
        ).where(Employee.id == employee_id).with_for_update().execution_options(populate_existing=True)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_employee_by_registration(self, registration_number: str) -> Employee | None:
        stmt = select(Employee).where(Employee.registration_number == registration_number)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_employees(self, filters: EmployeeFilters) -> tuple[Sequence[Employee], int]:
        """Colaboradores filtrados e o total sem a paginação."""
        conditions = filters.conditions()
        stmt = select(Employee).options(
            selectinload(Employee.sector).selectinload(Sector.unit)
        ).where(*conditions).order_by(Employee.name, Employee.id).offset(filters.offset)
        if filters.limit is not None:
            stmt = stmt.limit(filters.limit)
        rows = (await self.session.execute(stmt)).scalars().all()
        if filters.limit is None and not filters.offset:
            return rows, len(rows)
        total = await self.session.scalar(select(func.count()).select_from(Employee).where(*conditions))
        return rows, int(total or 0)

    async def serialize_hierarchy_changes(self) -> None:
        """Uma troca de gestor por vez, até o fim da transação: duas válidas sozinhas podem, juntas, fechar um ciclo."""
        if self.session.get_bind().dialect.name == "postgresql":  # o SQLite dos testes não tem esta trava
            await self.session.execute(text("SELECT pg_advisory_xact_lock(hashtext('organization:hierarchy'))"))

    async def manager_of(self, employee_id: uuid.UUID) -> uuid.UUID | None:
        return await self.session.scalar(select(Employee.manager_id).where(Employee.id == employee_id))

    async def create_employee(self, employee: Employee) -> Employee:
        self.session.add(employee)
        await self.session.flush()
        return employee

    async def update_employee(self, employee: Employee) -> Employee:
        await self.session.flush()
        return employee
