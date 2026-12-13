"""CLI script to bootstrap or update the configured superuser admin account."""

import argparse
import asyncio
import logging
import os
import sys
import uuid
from pathlib import Path

# Add backend directory to sys.path when executed directly
backend_dir = Path(__file__).resolve().parent.parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))


async def bootstrap_admin(*, purge_default_admin: bool = False) -> None:
    """Create or update the configured superuser and ensure a linked Candidate record."""
    from sqlalchemy import delete, select

    from app.core.config import settings
    from app.core.database import AsyncSessionLocal
    from app.core.security import get_password_hash
    from app.models.candidate import Candidate
    from app.models.user import User

    logging.basicConfig(
        level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger("bootstrap_admin")

    admin_email = (settings.ADMIN_EMAIL or "").strip().lower()
    if not admin_email:
        logger.info("ADMIN_EMAIL is not configured; skipping superuser bootstrap.")
        return

    async with AsyncSessionLocal() as session:
        if purge_default_admin and admin_email != "admin@example.com":
            old_admin_res = await session.execute(
                select(User).where(User.email == "admin@example.com")
            )
            old_admin = old_admin_res.scalar_one_or_none()
            if old_admin:
                await session.execute(delete(Candidate).where(Candidate.user_id == old_admin.id))
                await session.execute(delete(User).where(User.id == old_admin.id))
                logger.info("Purged deprecated default 'admin@example.com' account from database.")

        stmt = select(User).where(User.email == admin_email)
        result = await session.execute(stmt)
        admin_user = result.scalar_one_or_none()

        admin_name = settings.ADMIN_NAME or "Administrator"
        if not admin_user:
            if not settings.ADMIN_INITIAL_PASSWORD:
                logger.info(
                    "Superuser account '%s' not created yet. Provide ADMIN_INITIAL_PASSWORD env var.",
                    admin_email,
                )
                return
            admin_user = User(
                id=uuid.uuid4(),
                email=admin_email,
                hashed_password=get_password_hash(settings.ADMIN_INITIAL_PASSWORD),
                full_name=admin_name,
                is_active=True,
                is_superuser=True,
            )
            session.add(admin_user)
            await session.flush()
            logger.info("Initialized Superuser account: %s", admin_email)
        else:
            admin_user.is_superuser = True
            if (
                settings.ADMIN_INITIAL_PASSWORD
                and os.getenv("ADMIN_FORCE_RESET_PASSWORD", "").lower() == "true"
            ):
                admin_user.hashed_password = get_password_hash(settings.ADMIN_INITIAL_PASSWORD)
                logger.info("Force-reset password for Superuser: %s", admin_email)
            else:
                logger.info("Updated Superuser status for: %s (password unchanged)", admin_email)

        cand_stmt = (
            select(Candidate)
            .where((Candidate.user_id == admin_user.id) | (Candidate.user_id.is_(None)))
            .order_by(Candidate.created_at.asc())
            .limit(1)
        )
        cand_res = await session.execute(cand_stmt)
        candidate = cand_res.scalar_one_or_none()
        if candidate:
            if not candidate.user_id:
                candidate.user_id = admin_user.id
        else:
            session.add(
                Candidate(
                    id=uuid.uuid4(),
                    user_id=admin_user.id,
                    full_name=admin_user.full_name,
                    email=admin_user.email,
                )
            )

        await session.commit()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Bootstrap or update the configured admin superuser account."
    )
    parser.add_argument(
        "--purge-default-admin",
        action="store_true",
        help="Delete deprecated default admin@example.com user and candidate if present.",
    )
    args = parser.parse_args()
    asyncio.run(bootstrap_admin(purge_default_admin=args.purge_default_admin))


if __name__ == "__main__":
    main()
