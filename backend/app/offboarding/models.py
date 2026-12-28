"""
Desligamento operacional (Models): o acompanhamento do que a TI precisa fazer quando alguém sai (ADR-028, Entrega 3).

O processo não guarda cópia de equipamentos nem do estado da conta: os dois são lidos na hora, dos módulos donos. Também
não guarda o motivo do desligamento. O histórico das ações fica na auditoria (``entity_type="offboarding"``).
"""

import enum
import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.timestamps import TimestampMixin
from app.database import Base
from app.identity.models import UserAccount
from app.organization.models import Employee


class ProcessStatus(enum.StrEnum):
    OPEN = "OPEN"
    COMPLETED = "COMPLETED"
    CANCELED = "CANCELED"


class TaskStatus(enum.StrEnum):
    PENDING = "PENDING"
    DONE = "DONE"
    NOT_APPLICABLE = "NOT_APPLICABLE"


def _user_fk() -> Mapped[uuid.UUID | None]:
    return mapped_column(ForeignKey("user_accounts.id", ondelete="SET NULL"), nullable=True)


class OffboardingProcess(Base, TimestampMixin):
    __tablename__ = "offboarding_processes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    employee_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=ProcessStatus.OPEN.value, index=True)
    # Só para organizar o trabalho: nada é desligado sozinho nesta data.
    planned_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    responsible_id: Mapped[uuid.UUID | None] = _user_fk()
    opened_by_id: Mapped[uuid.UUID | None] = _user_fk()
    closed_by_id: Mapped[uuid.UUID | None] = _user_fk()
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    employee: Mapped[Employee] = relationship(Employee, lazy="selectin")
    responsible: Mapped[UserAccount | None] = relationship(UserAccount, foreign_keys=[responsible_id], lazy="selectin")
    opened_by: Mapped[UserAccount | None] = relationship(UserAccount, foreign_keys=[opened_by_id], lazy="selectin")
    closed_by: Mapped[UserAccount | None] = relationship(UserAccount, foreign_keys=[closed_by_id], lazy="selectin")
    tasks: Mapped[list["OffboardingTask"]] = relationship(
        "OffboardingTask", back_populates="process", cascade="all, delete-orphan", lazy="selectin",
        order_by="(OffboardingTask.sort, OffboardingTask.created_at)",
    )

    __table_args__ = (
        Index(
            "uq_offboarding_one_open_per_employee", "employee_id", unique=True,
            postgresql_where=text("status = 'OPEN'"), sqlite_where=text("status = 'OPEN'"),
        ),
    )


class OffboardingTask(Base, TimestampMixin):
    __tablename__ = "offboarding_tasks"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    process_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("offboarding_processes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=TaskStatus.PENDING.value)
    responsible_id: Mapped[uuid.UUID | None] = _user_fk()
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_by_id: Mapped[uuid.UUID | None] = _user_fk()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sort: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    process: Mapped[OffboardingProcess] = relationship(OffboardingProcess, back_populates="tasks")
    responsible: Mapped[UserAccount | None] = relationship(UserAccount, foreign_keys=[responsible_id], lazy="selectin")
    completed_by: Mapped[UserAccount | None] = relationship(
        UserAccount, foreign_keys=[completed_by_id], lazy="selectin"
    )
