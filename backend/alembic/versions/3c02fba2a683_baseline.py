"""baseline

Revision ID: 3c02fba2a683
Revises: 
Create Date: 2026-04-16 11:41:17.117028

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


def upgrade() -> None:
    pass

def downgrade() -> None:
    pass


# revision identifiers, used by Alembic.
revision: str = '3c02fba2a683'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None
