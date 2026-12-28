"""
MOD-02 — Organização (Services)

Regras de negócio para as entidades da organização.
Comunica-se com outros módulos via barramento de eventos (ex: funcionário criado).
"""

import uuid
from typing import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.repository import AuditRepository
from app.core.events import Event, event_bus
from app.core.exceptions import BusinessRuleException, ConflictException, NotFoundException, ValidationException
from app.identity.services import Actor, IdentityService
from app.organization.models import Company, Employee, Sector, Unit
from app.organization.repository import EmployeeFilters, OrganizationRepository
from app.organization.schemas import (
    CompanyCreate,
    CompanyUpdate,
    EmployeeCreate,
    EmployeeExtraFields,
    EmployeeUpdate,
    SectorCreate,
    SectorUpdate,
    UnitCreate,
    UnitUpdate,
)


async def ensure_can_receive_assets(session: AsyncSession, employee_id: uuid.UUID) -> None:
    """Equipamento só vai para colaborador existente e não desligado (trava contra desligamento simultâneo)."""
    employee = await session.get(Employee, employee_id, with_for_update={"read": True}, populate_existing=True)
    if employee is None:
        raise NotFoundException("Colaborador", employee_id)
    if employee.is_offboarded:
        raise BusinessRuleException("Colaborador desligado não pode receber equipamento.", rule="employee.offboarded")


class OrganizationService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = OrganizationRepository(session)

    # ==========================================================================
    # Company
    # ==========================================================================

    async def get_company(self) -> Company:
        company = await self.repo.get_company()
        if not company:
            raise NotFoundException("Empresa", "não configurada")
        return company

    async def initialize_company(self, schema: CompanyCreate) -> Company:
        existing = await self.repo.get_company()
        if existing:
            raise ConflictException("A empresa já foi inicializada.")
        
        company = Company(name=schema.name, cnpj=schema.cnpj)
        return await self.repo.create_company(company)

    async def update_company(self, schema: CompanyUpdate) -> Company:
        company = await self.get_company()
        if schema.name is not None:
            company.name = schema.name
        if schema.cnpj is not None:
            company.cnpj = schema.cnpj
        if schema.logo_url is not None:
            company.logo_url = schema.logo_url

        return await self.repo.update_company(company)

    # ==========================================================================
    # Unit
    # ==========================================================================

    async def get_unit(self, unit_id: uuid.UUID, include_inactive: bool = False) -> Unit:
        unit = await self.repo.get_unit(unit_id, include_inactive=include_inactive)
        if not unit:
            raise NotFoundException("Unidade", unit_id)
        return unit

    async def list_units(self, include_inactive: bool = True) -> Sequence[Unit]:
        return await self.repo.list_units(include_inactive=include_inactive)

    async def _ensure_unit_code_available(self, code: str) -> None:
        if await self.repo.get_unit_by_code(code):
            raise ConflictException(f"Já existe uma unidade com o código '{code}'.", {"field": "code"})

    async def create_unit(self, schema: UnitCreate) -> Unit:
        company = await self.get_company()
        company_id = schema.company_id or company.id

        await self._ensure_unit_code_available(schema.code)
        
        unit = Unit(
            company_id=company_id,
            name=schema.name,
            code=schema.code,
            type=schema.type,
            address=schema.address,
            is_active=schema.is_active if schema.is_active is not None else True,
        )
        return await self.repo.create_unit(unit)

    async def update_unit(self, unit_id: uuid.UUID, schema: UnitUpdate) -> Unit:
        unit = await self.get_unit(unit_id, include_inactive=True)
        
        if schema.name is not None:
            unit.name = schema.name
        if schema.code is not None and schema.code != unit.code:
            await self._ensure_unit_code_available(schema.code)
            unit.code = schema.code
        if schema.type is not None:
            unit.type = schema.type
        if schema.address is not None:
            unit.address = schema.address
        if schema.is_active is not None:
            unit.is_active = schema.is_active
            if not schema.is_active and unit.deleted_at is None:
                unit.soft_delete()
            elif schema.is_active and unit.deleted_at is not None:
                unit.restore()
            
        return await self.repo.update_unit(unit)

    async def delete_unit(self, unit_id: uuid.UUID) -> None:
        unit = await self.get_unit(unit_id, include_inactive=True)
        unit.soft_delete()
        await self.repo.update_unit(unit)

    # ==========================================================================
    # Sector
    # ==========================================================================

    async def get_sector(self, sector_id: uuid.UUID, include_inactive: bool = False) -> Sector:
        sector = await self.repo.get_sector(sector_id, include_inactive=include_inactive)
        if not sector:
            raise NotFoundException("Setor", sector_id)
        return sector

    async def list_sectors(self, unit_id: uuid.UUID | None = None, include_inactive: bool = True) -> Sequence[Sector]:
        return await self.repo.list_sectors(unit_id, include_inactive=include_inactive)

    async def _ensure_sector_code_available(self, code: str) -> None:
        if await self.repo.get_sector_by_code(code):
            raise ConflictException(f"Já existe um setor com o código '{code}'.", {"field": "code"})

    async def create_sector(self, schema: SectorCreate) -> Sector:
        await self.get_unit(schema.unit_id, include_inactive=True)  # Valida se a unidade existe
        await self._ensure_sector_code_available(schema.code)
        
        sector = Sector(
            unit_id=schema.unit_id,
            name=schema.name,
            code=schema.code,
            is_active=schema.is_active if schema.is_active is not None else True,
        )
        sector = await self.repo.create_sector(sector)
        return await self.get_sector(sector.id, include_inactive=True)

    async def update_sector(self, sector_id: uuid.UUID, schema: SectorUpdate) -> Sector:
        sector = await self.get_sector(sector_id, include_inactive=True)
        
        if schema.name is not None:
            sector.name = schema.name
        if schema.code is not None and schema.code != sector.code:
            await self._ensure_sector_code_available(schema.code)
            sector.code = schema.code
        if schema.unit_id is not None:
            await self.get_unit(schema.unit_id, include_inactive=True)
            sector.unit_id = schema.unit_id
        if schema.is_active is not None:
            sector.is_active = schema.is_active
            if not schema.is_active and sector.deleted_at is None:
                sector.soft_delete()
            elif schema.is_active and sector.deleted_at is not None:
                sector.restore()
            
        await self.repo.update_sector(sector)
        return await self.get_sector(sector.id, include_inactive=True)

    async def delete_sector(self, sector_id: uuid.UUID) -> None:
        sector = await self.get_sector(sector_id, include_inactive=True)
        sector.soft_delete()
        await self.repo.update_sector(sector)

    # ==========================================================================
    # Employee
    # ==========================================================================

    async def get_employee(self, employee_id: uuid.UUID, include_inactive: bool = False) -> Employee:
        employee = await self.repo.get_employee(employee_id, include_inactive=include_inactive)
        if not employee:
            raise NotFoundException("Colaborador", employee_id)
        return employee

    async def list_employees(self, filters: EmployeeFilters | None = None) -> tuple[Sequence[Employee], int]:
        return await self.repo.list_employees(filters or EmployeeFilters())

    async def _ensure_valid_manager(self, manager_id: uuid.UUID, employee_id: uuid.UUID | None) -> None:
        """Gestor existente e fora da própria linha de subordinados (A gerencia B, que gerencia A)."""
        if manager_id == employee_id:
            raise BusinessRuleException("Um colaborador não pode ser gestor de si mesmo.")
        await self.get_employee(manager_id, include_inactive=True)
        seen: set[uuid.UUID] = set()
        above = await self.repo.manager_of(manager_id)
        while employee_id is not None and above is not None and above not in seen:
            if above == employee_id:
                raise BusinessRuleException(
                    "O gestor escolhido é subordinado deste colaborador.", rule="employee.manager_cycle"
                )
            seen.add(above)
            above = await self.repo.manager_of(above)

    @staticmethod
    def _ensure_valid_period(employee: Employee) -> None:
        start, end = employee.admission_date, employee.expected_end_date
        if start and end and end < start:
            raise ValidationException(
                "O fim previsto não pode ser anterior à admissão.", {"field": "expected_end_date"}
            )

    async def _validate_unit_sector(self, unit_id: uuid.UUID, sector_id: uuid.UUID) -> None:
        """Garante que unidade e setor existem e que o setor pertence à unidade."""
        await self.get_unit(unit_id, include_inactive=True)
        sector = await self.get_sector(sector_id, include_inactive=True)
        if sector.unit_id != unit_id:
            raise BusinessRuleException(
                "O setor informado não pertence à unidade do colaborador.",
                rule="employee.sector_in_unit",
            )

    async def create_employee(self, schema: EmployeeCreate) -> Employee:
        sector = await self.get_sector(schema.sector_id, include_inactive=True)
        unit_id = schema.unit_id or sector.unit_id
        await self._validate_unit_sector(unit_id, schema.sector_id)
        
        if schema.manager_id:
            await self._ensure_valid_manager(schema.manager_id, None)
            
        reg = schema.registration_number or schema.registration
        if not reg:
            raise BusinessRuleException("Matrícula é obrigatória.")

        existing = await self.repo.get_employee_by_registration(reg)
        if existing:
            raise ConflictException("Matrícula já cadastrada.", {"field": "registration_number"})
            
        employee = Employee(
            unit_id=unit_id,
            sector_id=schema.sector_id,
            manager_id=schema.manager_id,
            name=schema.name,
            registration_number=reg,
            position=schema.position or schema.job_title,
            phone=schema.phone,
            status=schema.status,
            is_active=True,
            **{name: getattr(schema, name) for name in EmployeeExtraFields.model_fields},
        )
        self._ensure_valid_period(employee)
        if schema.status == "DESLIGADO" or not schema.is_active:
            # Cadastro que já nasce desligado (histórico): ainda não existe conta a encerrar.
            employee.soft_delete()
            employee.status = "DESLIGADO"
            employee.deactivated_at = employee.deleted_at
        
        employee = await self.repo.create_employee(employee)
        
        await event_bus.emit(Event(
            event_type="employee.created",
            entity_type="employee",
            entity_id=employee.id,
            data={"registration": employee.registration_number}
        ))
        
        return await self.get_employee(employee.id, include_inactive=True)

    async def update_employee(self, employee_id: uuid.UUID, schema: EmployeeUpdate, actor: Actor) -> Employee:
        if schema.manager_id is not None:
            # Antes da trava do colaborador: gravar o gestor também trava a linha dele, e a ordem inversa daria impasse.
            await self.repo.serialize_hierarchy_changes()
        employee = await self._lock_employee(employee_id)
        self._reject_contradictory_status(schema.status, schema.is_active)
        before = self._snapshot(employee)

        if schema.sector_id is not None:
            sector = await self.get_sector(schema.sector_id, include_inactive=True)
            unit_id = schema.unit_id or sector.unit_id
            await self._validate_unit_sector(unit_id, schema.sector_id)
            employee.unit_id = unit_id
            employee.sector_id = schema.sector_id
        elif schema.unit_id is not None:
            await self._validate_unit_sector(schema.unit_id, employee.sector_id)
            employee.unit_id = schema.unit_id
            
        if "manager_id" in schema.model_fields_set:  # nulo explícito retira o gestor
            if schema.manager_id is not None and schema.manager_id != employee.manager_id:
                await self._ensure_valid_manager(schema.manager_id, employee.id)
            employee.manager_id = schema.manager_id

        if schema.name is not None:
            employee.name = schema.name
        pos = schema.position if schema.position is not None else schema.job_title
        if pos is not None:
            employee.position = pos
        if schema.phone is not None:
            employee.phone = schema.phone
            
        reg = schema.registration_number if schema.registration_number is not None else schema.registration
        if reg is not None and reg != employee.registration_number:
            existing = await self.repo.get_employee_by_registration(reg)
            if existing:
                raise ConflictException("Matrícula já cadastrada.", {"field": "registration_number"})
            employee.registration_number = reg

        for name in EmployeeExtraFields.model_fields.keys() & schema.model_fields_set:
            setattr(employee, name, getattr(schema, name))
        self._ensure_valid_period(employee)

        if schema.status == "DESLIGADO" or schema.is_active is False:
            await self._offboard(employee, actor)
        elif (schema.status is not None and employee.is_offboarded) or (schema.is_active and not employee.is_active):
            await self._reactivate(employee, schema.status or "ATIVO", actor)
        elif schema.status is not None:
            employee.status = schema.status  # ATIVO <-> AFASTADO: não mexe no acesso (ADR-028)

        await self.repo.update_employee(employee)
        changed = sorted(name for name, value in self._snapshot(employee).items() if value != before[name])
        if changed:
            await self._audit_employee("employee.updated", employee, {"changed": changed}, actor)
        return await self.get_employee(employee.id, include_inactive=True)

    @staticmethod
    def _snapshot(employee: Employee) -> dict:
        """Campos do cadastro para saber o que mudou (a auditoria leva só os nomes). Desligar e reativar têm evento próprio."""
        names = ("unit_id", "sector_id", "manager_id", "name", "registration_number", "position", "phone")
        values = {name: getattr(employee, name) for name in (*names, *EmployeeExtraFields.model_fields)}
        return values | {"on_leave": employee.status == "AFASTADO"}

    async def delete_employee(self, employee_id: uuid.UUID, actor: Actor) -> None:
        await self._offboard(await self._lock_employee(employee_id), actor)

    # --- Desligamento (ADR-028): único lugar que desliga ou reativa um colaborador ------------------

    async def _lock_employee(self, employee_id: uuid.UUID) -> Employee:
        employee = await self.repo.lock_employee(employee_id)
        if not employee:
            raise NotFoundException("Colaborador", employee_id)
        return employee

    @staticmethod
    def _reject_contradictory_status(status: str | None, is_active: bool | None) -> None:
        if status is None or is_active is None:
            return
        if (status == "DESLIGADO") == is_active:
            raise ValidationException("Situação e indicador de ativo se contradizem.", {"field": "status"})

    async def _offboard(self, employee: Employee, actor: Actor) -> None:
        """
        Desliga o colaborador e encerra o acesso local na mesma transação. Repetir não muda nada nem audita de novo;
        se a pessoa já estava desligada mas a conta ficou aberta (caso anterior ao ADR-028), a repetição a encerra.
        """
        transition = not (employee.status == "DESLIGADO" and not employee.is_active and employee.deleted_at is not None)
        account = await IdentityService(self.session).close_account_of_employee(
            employee.id, actor, offboarding=transition
        )
        if transition:
            employee.soft_delete()
            employee.status = "DESLIGADO"
            employee.deactivated_at = employee.deleted_at
            await self.repo.update_employee(employee)
        if transition or account == "closed":
            await self._audit_employee("employee.offboarded", employee, {"account": account}, actor)

    async def _reactivate(self, employee: Employee, status: str, actor: Actor) -> None:
        """Volta o cadastro. A conta continua encerrada: reativá-la é outra operação, em Usuários."""
        employee.restore()
        employee.deactivated_at = None
        employee.status = status
        await self.repo.update_employee(employee)
        await self._audit_employee("employee.reactivated", employee, {"status": status}, actor)

    async def _audit_employee(self, event_type: str, employee: Employee, data: dict, actor: Actor) -> None:
        """Mesma transação da mudança: sem o registro, a mudança também não vale. Sem dados pessoais no evento."""
        await AuditRepository(self.session).create(
            event_type=event_type, entity_type="employee", entity_id=employee.id, data=data, user_id=actor.id
        )
