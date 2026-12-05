from alembic import context
from sqlalchemy import create_engine
from common.config import db_url
from services.placement.models import Base
engine=create_engine(db_url('placement'))
with engine.connect() as connection:
    context.configure(connection=connection,target_metadata=Base.metadata)
    with context.begin_transaction():context.run_migrations()
engine.dispose()
