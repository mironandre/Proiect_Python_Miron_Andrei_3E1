"""CLI entry point for database seeding: ``python -m scripts.seed [--demo]``."""

from __future__ import annotations

import argparse
import asyncio

from app.db.seed import seed_admin
from app.db.session import async_session_factory


async def _run(demo: bool) -> None:
    async with async_session_factory() as db:
        await seed_admin(db)
        if demo:
            # Demo data (exercises, patients, plans) is seeded from Phase 2+.
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed the Motion Rehab database.")
    parser.add_argument(
        "--demo", action="store_true", help="Also create demo data (later phases)."
    )
    args = parser.parse_args()
    asyncio.run(_run(args.demo))


if __name__ == "__main__":
    main()
