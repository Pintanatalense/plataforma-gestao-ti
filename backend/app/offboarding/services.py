"""
Desligamento operacional (Services): acompanha a saída de um colaborador até não restar pendência.

Desligar continua sendo responsabilidade de ``OrganizationService`` (ADR-028, Entrega 1): aqui só se chama aquela regra,
com as mesmas permissões. As conferências de acesso e de equipamentos são calculadas na hora; ninguém as marca à mão.

Confidencialidade: só entra quem tem ``organization.offboarding.manage``; ninguém vê o próprio processo (nem que ele
existe); a auditoria leva apenas identificadores, porque quem lê a auditoria não necessariamente pode saber da saída.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.repository import AuditRepository
from app.core.access import AccessContext
from app.core.exceptions import (
    BusinessRuleException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
    ValidationException,
)
from app.employee_center.schemas import PersonRef
from app.employee_center.services import EmployeeCenterService
from app.identity.models import UserAccount
from app.identity.services import Actor
from app.offboarding.models import OffboardingProcess, OffboardingTask, ProcessStatus, TaskStatus
from app.offboarding.repository import OffboardingRepository
from app.offboarding.schemas import (
    HistoryEntry,
    Pending,
    ProcessCreate,
    ProcessOut,
    ProcessSummary,
    ProcessUpdate,
    TaskCreate,
    TaskOut,
    TaskUpdate,
    UserRef,
)
from app.organization.repository import OrganizationRepository
from app.organization.services import OrganizationService

MANAGE = "organization.offboarding.manage"
ENTITY = "offboarding"

# Lembretes do que o sistema não faz sozinho. Podem ser dispensados com justificativa, e outros podem ser incluídos.
DEFAULT_TASKS = (
    "Encerrar o e-mail corporativo e definir para onde vão as mensagens",
    "Encerrar os acessos externos (rede, VPN, ERP e outros sistemas)",
    "Recuperar as licenças atribuídas à pessoa",
    "Transferir os arquivos de trabalho e as responsabilidades",
    "Recolher acessórios sem patrimônio (carregador, crachá, chaves)",
)


def _user(user: UserAccount | None) -> UserRef | None:
    if user is None:
        return None
    return UserRef(id=user.id, name=user.employee.name if user.employee else user.email)


class OffboardingService:
    def __init__(self, session: AsyncSession, access: AccessContext):
        self.session = session
        self.access = access
        self.repo = OffboardingRepository(session)
        self.organization = OrganizationService(session)

    # --- Leitura ----------------------------------------------------------------------------------------------

    async def _load(self, process_id: uuid.UUID, *, lock: bool = False) -> OffboardingProcess:
        process = await self.repo.get(process_id, lock=lock)
        # o próprio desligamento responde como se não existisse
        if process is None or process.employee_id == self.access.employee_id:
            raise NotFoundException("Processo de desligamento", process_id)
        return process

    async def _load_open(self, process_id: uuid.UUID) -> OffboardingProcess:
        process = await self._load(process_id, lock=True)
        if process.status != ProcessStatus.OPEN.value:
            raise ConflictException("Este processo de desligamento já foi encerrado.", {"rule": "offboarding.closed"})
        return process

    async def list_processes(
        self, *, status: str | None, employee_id: uuid.UUID | None, limit: int, offset: int
    ) -> tuple[list[ProcessSummary], int]:
        rows, total = await self.repo.list_processes(
            status=status, employee_id=employee_id, exclude_employee_id=self.access.employee_id,
            limit=limit, offset=offset,
        )
        ids = [p.employee_id for p in rows]
        assets, accounts = await self.repo.asset_counts(ids), await self.repo.accounts_of(ids)
        return [
            self._summary(p, assets.get(p.employee_id, 0), accounts.get(p.employee_id, False)) for p in rows
        ], total

    @staticmethod
    def _summary(process: OffboardingProcess, assets: int, account_open: bool) -> ProcessSummary:
        pending = None
        if process.status == ProcessStatus.OPEN.value:
            pending = Pending(
                employee_active=not process.employee.is_offboarded, account_open=account_open, assets=assets,
                tasks=sum(t.is_required and t.status == TaskStatus.PENDING.value for t in process.tasks),
            )
        return ProcessSummary(
            id=process.id, status=process.status, employee=PersonRef.model_validate(process.employee),
            planned_date=process.planned_date, responsible=_user(process.responsible), created_at=process.created_at,
            closed_at=process.closed_at, tasks_total=len(process.tasks),
            tasks_done=sum(t.status != TaskStatus.PENDING.value for t in process.tasks), pending=pending,
        )

    async def get(self, process_id: uuid.UUID) -> ProcessOut:
        return await self._detail(await self._load(process_id))

    async def _detail(self, process: OffboardingProcess) -> ProcessOut:
        assets = await EmployeeCenterService(self.session).get_assets(process.employee_id)
        accounts = await self.repo.accounts_of([process.employee_id])
        opened_at, closed_at = _utc(process.created_at), process.closed_at and _utc(process.closed_at)
        is_open = process.status == ProcessStatus.OPEN.value
        pending = [*assets.current, *assets.reserved] if is_open else []
        summary = self._summary(process, len(pending), accounts.get(process.employee_id, False))
        return ProcessOut(
            **dict(summary), opened_by=_user(process.opened_by), closed_by=_user(process.closed_by),
            cancel_reason=process.cancel_reason, has_account=process.employee_id in accounts,
            tasks=[self._task_out(t) for t in process.tasks], assets_pending=pending,
            assets_returned=[
                a for a in assets.returned
                if _utc(a.returned_at) >= opened_at and (closed_at is None or _utc(a.returned_at) <= closed_at)
            ],
        )

    @staticmethod
    def _task_out(task: OffboardingTask) -> TaskOut:
        return TaskOut(
            id=task.id, title=task.title, is_required=task.is_required, status=task.status,
            responsible=_user(task.responsible), due_date=task.due_date, note=task.note,
            completed_by=_user(task.completed_by), completed_at=task.completed_at,
        )

    async def responsibles(self) -> list[UserRef]:
        return sorted((_user(u) for u in await self.repo.eligible_users(MANAGE)), key=lambda u: u.name.lower())

    async def history(self, process_id: uuid.UUID) -> list[HistoryEntry]:
        process = await self._load(process_id)
        titles = {str(t.id): t.title for t in process.tasks}
        return [
            HistoryEntry(
                id=log.id, event_type=log.event_type, created_at=log.created_at, author=log.user_name,
                task=titles.get(log.data.get("task_id", "")), status=log.data.get("status"),
            )
            for log in await AuditRepository(self.session).get_by_entity(ENTITY, process.id)
        ]

    # --- Ações ------------------------------------------------------------------------------------------------

    async def open(self, schema: ProcessCreate) -> ProcessOut:
        if schema.employee_id == self.access.employee_id:
            raise ForbiddenException("O seu próprio desligamento precisa ser conduzido por outra pessoa.")
        # trava o colaborador: dois pedidos simultâneos não abrem dois processos
        employee = await OrganizationRepository(self.session).lock_employee(schema.employee_id)
        if employee is None:
            raise NotFoundException("Colaborador", schema.employee_id)
        already_open = ConflictException(
            "Já existe um processo de desligamento aberto para este colaborador.", {"rule": "offboarding.already_open"}
        )
        if await self.repo.open_for(employee.id):
            raise already_open
        await self._ensure_responsible(schema.responsible_id, employee.id)
        process = OffboardingProcess(
            employee_id=employee.id, planned_date=schema.planned_date, responsible_id=schema.responsible_id,
            opened_by_id=self.access.user_id,
            tasks=[OffboardingTask(title=title, sort=index) for index, title in enumerate(DEFAULT_TASKS)],
        )
        try:
            await self.repo.add(process)
        except IntegrityError as exc:  # última defesa: índice único parcial
            raise already_open from exc
        await self._audit("offboarding.opened", process)
        return await self._reload(process)

    async def update(self, process_id: uuid.UUID, schema: ProcessUpdate) -> ProcessOut:
        process = await self._load_open(process_id)
        await self._apply(process, schema, process, "offboarding.updated")
        return await self._reload(process)

    async def add_task(self, process_id: uuid.UUID, schema: TaskCreate) -> ProcessOut:
        process = await self._load_open(process_id)
        await self._ensure_responsible(schema.responsible_id, process.employee_id)
        task = OffboardingTask(
            process_id=process.id, sort=max((t.sort for t in process.tasks), default=-1) + 1, **schema.model_dump()
        )
        await self.repo.add(task)
        await self._audit("offboarding.task_added", process, task_id=str(task.id))
        return await self._reload(process)

    async def update_task(self, process_id: uuid.UUID, task_id: uuid.UUID, schema: TaskUpdate) -> ProcessOut:
        process = await self._load_open(process_id)
        task = next((t for t in process.tasks if t.id == task_id), None)
        if task is None:
            raise NotFoundException("Tarefa", task_id)
        status = schema.status or task.status
        note = (schema.note if "note" in schema.model_fields_set else task.note) or None
        if status == TaskStatus.NOT_APPLICABLE.value and not note:
            raise ValidationException("Informe por que a tarefa não se aplica.", {"field": "note"})

        await self._apply(
            task, schema.model_copy(update={"note": note}), process, "offboarding.task_updated", task_id=str(task.id),
            skip={"status"},
        )
        if status != task.status:
            done = status != TaskStatus.PENDING.value
            task.status = status
            task.completed_by_id = self.access.user_id if done else None
            task.completed_at = datetime.now(timezone.utc) if done else None
            await self._audit("offboarding.task_status", process, task_id=str(task.id), status=status)
        return await self._reload(process)

    async def _apply(self, row, schema, process: OffboardingProcess, event: str, *, skip=frozenset(), **data) -> None:
        """Grava só os campos enviados que mudaram; a auditoria recebe os nomes, nunca o conteúdo."""
        changed = [
            name for name in sorted(schema.model_fields_set - skip) if getattr(row, name) != getattr(schema, name)
        ]
        if "responsible_id" in changed:
            await self._ensure_responsible(schema.responsible_id, process.employee_id)
        for name in changed:
            setattr(row, name, getattr(schema, name))
        if changed:
            await self._audit(event, process, changed=changed, **data)

    async def execute(self, process_id: uuid.UUID, actor: Actor) -> ProcessOut:
        """Desliga o colaborador e encerra a conta local agora, pela regra única da Entrega 1."""
        if not self.access.has("organization.employees.update"):
            raise ForbiddenException("Permissão 'organization.employees.update' necessária para desligar.")
        process = await self._load_open(process_id)
        account_open = (await self.repo.accounts_of([process.employee_id])).get(process.employee_id, False)
        if not process.employee.is_offboarded or account_open:
            await self.organization.delete_employee(process.employee_id, actor)
            await self._audit("offboarding.executed", process)
        return await self._reload(process)

    async def complete(self, process_id: uuid.UUID) -> ProcessOut:
        process = await self._load_open(process_id)
        # com o colaborador travado, ninguém o reativa nem lhe entrega equipamento durante a conferência
        await OrganizationRepository(self.session).lock_employee(process.employee_id)
        detail = await self._detail(process)
        if detail.pending.any:
            raise ConflictException(
                "Ainda há pendências: conclua o que falta antes de encerrar o processo.",
                {"rule": "offboarding.pending", "pending": detail.pending.model_dump()},
            )
        await self._close(process, ProcessStatus.COMPLETED, "offboarding.completed")
        return await self._reload(process)

    async def cancel(self, process_id: uuid.UUID, reason: str) -> ProcessOut:
        """Encerra o acompanhamento. Não reativa cadastro nem conta."""
        process = await self._load_open(process_id)
        process.cancel_reason = reason
        await self._close(process, ProcessStatus.CANCELED, "offboarding.canceled")
        return await self._reload(process)

    # --- Apoio ------------------------------------------------------------------------------------------------

    async def _close(self, process: OffboardingProcess, status: ProcessStatus, event: str) -> None:
        process.status = status.value
        process.closed_by_id = self.access.user_id
        process.closed_at = datetime.now(timezone.utc)
        await self._audit(event, process)

    async def _ensure_responsible(self, user_id: uuid.UUID | None, employee_id: uuid.UUID) -> None:
        """Só quem pode conduzir desligamentos: ser responsável revela quem está saindo."""
        if user_id is None:
            return
        user = next((u for u in await self.repo.eligible_users(MANAGE) if u.id == user_id), None)
        if user is None or user.employee_id == employee_id:
            raise BusinessRuleException(
                "O responsável precisa ter a permissão de conduzir desligamentos e não pode ser a própria pessoa.",
                rule="offboarding.responsible",
            )

    async def _audit(self, event: str, process: OffboardingProcess, **data) -> None:
        await self.session.flush()
        await AuditRepository(self.session).create(
            event_type=event, entity_type=ENTITY, entity_id=process.id, data=data, user_id=self.access.user_id
        )

    async def _reload(self, process: OffboardingProcess) -> ProcessOut:
        """Relê com as pessoas e tarefas recém-gravadas."""
        await self.session.flush()
        process_id = process.id
        self.session.expire(process)
        fresh = await self.repo.get(process_id, lock=True)
        return await self._detail(fresh)


def _utc(value: datetime) -> datetime:
    """O SQLite dos testes devolve data sem fuso; no PostgreSQL ela já vem em UTC."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
