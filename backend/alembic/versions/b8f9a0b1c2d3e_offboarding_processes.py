"""desligamento operacional: processo e checklist (ADR-028, Entrega 3)

Duas tabelas novas; nada existente muda. O histórico das ações fica na auditoria. Volta (downgrade): apaga os processos e
as tarefas (os registros de auditoria continuam).

Revision ID: b8f9a0b1c2d3e
Revises: a7e8f9a0b1c2d
Create Date: 2026-12-26 04:30:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers
revision: str = "b8f9a0b1c2d3e"
down_revision: Union[str, None] = "a7e8f9a0b1c2d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _user_fk(name: str) -> sa.Column:
    return sa.Column(name, sa.Uuid(), sa.ForeignKey("user_accounts.id", ondelete="SET NULL"), nullable=True)


def _timestamps() -> tuple[sa.Column, sa.Column]:
    return tuple(
        sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False)
        for name in ("created_at", "updated_at")
    )


def upgrade() -> None:
    op.create_table(
        "offboarding_processes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("employee_id", sa.Uuid(), sa.ForeignKey("employees.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("planned_date", sa.Date(), nullable=True),
        _user_fk("responsible_id"),
        _user_fk("opened_by_id"),
        _user_fk("closed_by_id"),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        *_timestamps(),
    )
    op.create_index("ix_offboarding_processes_employee_id", "offboarding_processes", ["employee_id"])
    op.create_index("ix_offboarding_processes_status", "offboarding_processes", ["status"])
    op.create_index(
        "uq_offboarding_one_open_per_employee", "offboarding_processes", ["employee_id"], unique=True,
        postgresql_where=sa.text("status = 'OPEN'"), sqlite_where=sa.text("status = 'OPEN'"),
    )
    op.create_table(
        "offboarding_tasks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "process_id", sa.Uuid(), sa.ForeignKey("offboarding_processes.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("is_required", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        _user_fk("responsible_id"),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        _user_fk("completed_by_id"),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sort", sa.Integer(), nullable=False),
        *_timestamps(),
    )
    op.create_index("ix_offboarding_tasks_process_id", "offboarding_tasks", ["process_id"])


def downgrade() -> None:
    op.drop_table("offboarding_tasks")
    op.drop_table("offboarding_processes")
