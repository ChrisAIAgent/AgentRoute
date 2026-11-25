from alembic import context
from app.config import DATABASE_URL
from app.db import make_engine
from app.models import Base

config = context.config

def run(connection):
    context.configure(connection=connection, target_metadata=Base.metadata, render_as_batch=True)
    with context.begin_transaction():
        context.run_migrations()

if context.is_offline_mode():
    context.configure(url=DATABASE_URL, target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
elif config.attributes.get("connection") is not None:
    run(config.attributes["connection"])
else:
    engine = make_engine(DATABASE_URL)
    with engine.connect() as connection:
        run(connection)
    engine.dispose()
