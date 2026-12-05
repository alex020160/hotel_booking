from pathlib import Path
from alembic import op
revision='0001'
down_revision=None
branch_labels=None
depends_on=None
def upgrade():
    sql=(Path(__file__).resolve().parents[1]/'initial.sql').read_text(encoding='utf-8')
    for statement in sql.split(';'):
        if statement.strip():op.execute(statement)
def downgrade():
    raise RuntimeError('Initial schema downgrade is disabled; restore a backup instead')
