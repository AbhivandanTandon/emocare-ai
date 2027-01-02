import logging

from sqlalchemy import func, select

from app.core.config import settings
from app.core.security import hash_password
from app.db.engine import AsyncSessionLocal
from app.db.models import User

logger = logging.getLogger("emocare.seed")


async def ensure_default_admin() -> None:
    """Create or promote the default admin from deployment secrets.

    The credentials deliberately come from environment variables/secrets,
    never from source code. If ADMIN_EMAIL and ADMIN_PASSWORD are both set,
    the account is created when missing and promoted/reactivated when present.
    The password is re-hashed from the secret on startup so rotating the
    ADMIN_PASSWORD secret also rotates the website admin password.
    """
    email = settings.ADMIN_EMAIL.strip().lower()
    password = settings.ADMIN_PASSWORD

    if not email and not password:
        return
    if not email or not password:
        logger.error(
            "Default admin seed skipped: ADMIN_EMAIL and ADMIN_PASSWORD "
            "must both be set."
        )
        return

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(User).where(func.lower(User.email) == email)
        )
        user = result.scalar_one_or_none()

        if user is None:
            user = User(
                email=email,
                hashed_password=hash_password(password),
                full_name=settings.ADMIN_FULL_NAME.strip() or "EmoCare Admin",
                role="admin",
                is_active=True,
                consent_model=True,
                consent_therapist=True,
                intake_completed=True,
            )
            session.add(user)
            action = "created"
        else:
            user.email = email
            user.hashed_password = hash_password(password)
            user.role = "admin"
            user.is_active = True
            user.intake_completed = True
            if not user.full_name:
                user.full_name = settings.ADMIN_FULL_NAME.strip() or "EmoCare Admin"
            action = "updated"

        await session.commit()
        logger.info("Default admin account %s for %s.", action, email)
