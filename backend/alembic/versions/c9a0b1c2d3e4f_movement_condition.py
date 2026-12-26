"""condição do equipamento na devolução (ADR-029)

Só acrescenta uma coluna opcional; devoluções antigas ficam sem condição registrada. Volta (downgrade): apaga a coluna.

Revision ID: c9a0b1c2d3e4f
Revises: b8f9a0b1c2d3e
Create Date: 2026-12-26 05:30:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers
revision: str = "c9a0b1c2d3e4f"
down_revision: Union[str, None] = "b8f9a0b1c2d3e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("asset_movements", sa.Column("condition", sa.String(length=20), nullable=True))


def downgrade() -> None:
    op.drop_column("asset_movements", "condition")
