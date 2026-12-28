"""Desligamento operacional (Schemas)."""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from app.employee_center.schemas import CustodyOut, PersonRef

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class ProcessCreate(BaseModel):
    employee_id: uuid.UUID
    planned_date: date | None = None
    responsible_id: uuid.UUID | None = None


class ProcessUpdate(BaseModel):
    """Campo ausente não altera; nulo limpa."""

    planned_date: date | None = None
    responsible_id: uuid.UUID | None = None


class ProcessCancel(BaseModel):
    reason: Reason


class TaskCreate(BaseModel):
    title: Title
    is_required: bool = True
    responsible_id: uuid.UUID | None = None
    due_date: date | None = None


class TaskUpdate(BaseModel):
    """Campo ausente não altera; nulo limpa responsável, prazo e observação."""

    status: Literal["PENDING", "DONE", "NOT_APPLICABLE"] | None = None
    responsible_id: uuid.UUID | None = None
    due_date: date | None = None
    note: Note | None = None


class UserRef(BaseModel):
    id: uuid.UUID
    name: str


class TaskOut(BaseModel):
    id: uuid.UUID
    title: str
    is_required: bool
    status: str
    responsible: UserRef | None = None
    due_date: date | None = None
    note: str | None = None
    completed_by: UserRef | None = None
    completed_at: datetime | None = None


class Pending(BaseModel):
    """O que falta para concluir."""

    employee_active: bool
    account_open: bool
    assets: int
    tasks: int

    @property
    def any(self) -> bool:
        return self.employee_active or self.account_open or bool(self.assets) or bool(self.tasks)


class ProcessSummary(BaseModel):
    id: uuid.UUID
    status: str
    employee: PersonRef
    planned_date: date | None = None
    responsible: UserRef | None = None
    created_at: datetime
    closed_at: datetime | None = None
    tasks_total: int
    tasks_done: int
    # Nulo em processo encerrado: as pendências de hoje não são as daquela época.
    pending: Pending | None = None


class ProcessOut(ProcessSummary):
    opened_by: UserRef | None = None
    closed_by: UserRef | None = None
    cancel_reason: str | None = None
    has_account: bool
    tasks: list[TaskOut]
    # Ainda com a pessoa (ou reservados para ela) e devolvidos desde a abertura.
    assets_pending: list[CustodyOut]
    assets_returned: list[CustodyOut]


class HistoryEntry(BaseModel):
    id: uuid.UUID
    event_type: str
    created_at: datetime
    author: str | None = None
    task: str | None = None
    status: str | None = None
