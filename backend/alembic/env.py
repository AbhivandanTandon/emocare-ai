import asyncio
import re
import ssl
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import settings
from app.db.engine import Base
from app.db import models  # noqa: F401 — register ORM metadata

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _sanitized_url() -> tuple[str, dict]:
    url = re.sub(r"[?&]sslmode=[^&]*", "", settings.DATABASE_URL)
    url = re.sub(r"[?&]ssl=[^&]*", "", url).rstrip("?&")
    connect_args = {}
    if any(k in settings.DATABASE_URL for k in ("neon.tech", "ssl=require", "sslmode=require")):
        connect_args["ssl"] = ssl.create_default_context()
    return url, connect_args


def run_migrations_offline() -> None:
    url, _ = _sanitized_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    url, connect_args = _sanitized_url()
    cfg = config.get_section(config.config_ini_section, {})
    cfg["sqlalchemy.url"] = url
    connectable = async_engine_from_config(
        cfg,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
