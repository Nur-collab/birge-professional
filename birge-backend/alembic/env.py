from alembic import context
from sqlalchemy import create_engine

import database
import models

config = context.config

# The runtime URL comes from the same place as the application, so migrations
# and the app can never point at different databases by accident.
config.set_main_option("sqlalchemy.url", database.DATABASE_URL.replace("%", "%%"))

target_metadata = models.Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=database.DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    is_sqlite = database.DATABASE_URL.startswith("sqlite")
    connect_args = (
        {"check_same_thread": False}
        if is_sqlite
        else {"options": "-c statement_timeout=120000 -c lock_timeout=10000"}
    )
    migration_engine = create_engine(
        database.DATABASE_URL,
        connect_args=connect_args,
        pool_pre_ping=True,
    )
    try:
        with migration_engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                render_as_batch=is_sqlite,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        migration_engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
