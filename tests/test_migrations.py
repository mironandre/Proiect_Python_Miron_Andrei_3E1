"""Migrations match models, and downgrade to base succeeds."""

from __future__ import annotations

from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

from alembic import command
from app.models import Base

_PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(_PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_PROJECT_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_migrations_match_models(tmp_path, monkeypatch):
    db_file = tmp_path / "migrations.db"
    sync_url = f"sqlite:///{db_file}"
    async_url = f"sqlite+aiosqlite:///{db_file}"

    # The async env.py reads DATABASE_URL from settings.
    monkeypatch.setenv("DATABASE_URL", async_url)
    from app.core.config import get_settings

    get_settings.cache_clear()

    cfg = _alembic_config(async_url)
    command.upgrade(cfg, "head")

    # Compare the upgraded schema against the model metadata using a sync engine.
    engine = create_engine(sync_url)
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={"compare_type": True, "render_as_batch": True},
        )
        diff = compare_metadata(context, Base.metadata)
    engine.dispose()

    assert diff == [], f"Schema drift detected: {diff}"

    command.downgrade(cfg, "base")
    get_settings.cache_clear()
