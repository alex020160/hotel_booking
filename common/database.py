from contextlib import contextmanager
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from common.config import db_url
from common.context import remaining

def session_factory(service):
    engine = create_engine(db_url(service), pool_size=2, max_overflow=1, pool_timeout=2, pool_pre_ping=True, isolation_level='READ COMMITTED', connect_args={'connect_timeout': 1, 'options': '-c timezone=UTC'})
    return sessionmaker(engine, expire_on_commit=False)

@contextmanager
def transaction(factory):
    with factory() as session, session.begin():
        budget = max(1, int(remaining()*1000))
        for key, value in [('transaction_timeout', budget), ('statement_timeout', min(2500, budget)), ('lock_timeout', min(2000, budget))]:
            session.execute(text(f"SET LOCAL {key} = '{value}ms'"))
        yield session
        remaining()


def ready(factory, service):
    with transaction(factory) as session:
        session.execute(text('SELECT 1'))
    return {'status': 'ready', 'service': service}
