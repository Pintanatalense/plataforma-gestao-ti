"""cadastro ampliado do colaborador (ADR-028, Entrega 2)

Só acrescenta colunas opcionais em ``employees``; nenhum dado existente muda. O e-mail corporativo é informado à parte:
não é copiado do login, porque os dois podem ser diferentes. Volta (downgrade): remove as colunas e o que foi preenchido.

Revision ID: a7e8f9a0b1c2d
Revises: d3e4f5a6b7c8d
Create Date: 2026-12-26 03:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers
revision: str = "a7e8f9a0b1c2d"
down_revision: Union[str, None] = "d3e4f5a6b7c8d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

COLUMNS = (
    ("corporate_email", sa.String(length=255)),
    ("extension", sa.String(length=20)),
    ("work_location", sa.String(length=120)),
    ("employment_type", sa.String(length=20)),
    ("admission_date", sa.Date()),
    ("expected_end_date", sa.Date()),
)


def upgrade() -> None:
    for name, type_ in COLUMNS:
        op.add_column("employees", sa.Column(name, type_, nullable=True))
    op.create_index("ix_employees_corporate_email", "employees", ["corporate_email"])


def downgrade() -> None:
    op.drop_index("ix_employees_corporate_email", table_name="employees")
    for name, _ in reversed(COLUMNS):
        op.drop_column("employees", name)
