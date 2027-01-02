import logging
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from jose import JWTError
from pydantic import BaseModel, EmailStr, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_event
from app.core.config import settings
from app.core.email import send_welcome_email
from app.core.security import (
    create_access_token,
    decode_token,
    hash_password,
    is_token_revoked,
    revoke_token,
    verify_password,
)
from app.db.engine import get_db
from app.db.models import User

logger = logging.getLogger("emocare.auth")

router = APIRouter(prefix="/auth", tags=["auth"])
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)
COOKIE_NAME = "access_token"


def _set_auth_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.COOKIE_SECURE or settings.ENVIRONMENT == "production",
        samesite=settings.COOKIE_SAMESITE,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )


class RegisterIn(BaseModel):
    email: EmailStr
    password: str
    full_name: str

    @field_validator("password", "full_name")
    @classmethod
    def required_text_not_blank(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("This field is required and cannot be empty.")
        return value


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    user_id: str
    full_name: str


async def get_current_user(
    request: Request,
    token: str | None = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    raw_token = token or request.cookies.get(COOKIE_NAME)
    if not raw_token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = decode_token(raw_token)
        if payload.get("type") != "access":
            raise HTTPException(status_code=401, detail="Invalid token type")
        if is_token_revoked(payload.get("jti")):
            raise HTTPException(status_code=401, detail="Token has been revoked")
        user_id = payload.get("sub")
    except JWTError:
        raise HTTPException(status_code=401, detail="Could not validate credentials")

    result = await db.execute(select(User).where(User.id == user_id))
    user   = result.scalar_one_or_none()
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="User not found or inactive")
    return user


def require_role(*roles):
    async def _check(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in roles:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return current_user
    return _check


# ── Background email sender with error logging ─────────────────

async def _send_welcome(email: str, full_name: str):
    try:
        result = await send_welcome_email(email, full_name)
        if result:
            logger.info("Welcome email sent to %s", email)
        else:
            logger.warning("Welcome email failed (no exception) for %s", email)
    except Exception as e:
        logger.error("Welcome email exception for %s: %s", email, e)


@router.post("/register", response_model=TokenOut)
async def register(
    body: RegisterIn,
    background_tasks: BackgroundTasks,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    email = str(body.email).strip().lower()
    exists = await db.execute(
        select(User).where(func.lower(User.email) == email)
    )
    if exists.scalar_one_or_none():
        raise HTTPException(status_code=400, detail="Email already registered")

    user = User(
        email=email,
        hashed_password=hash_password(body.password),
        full_name=body.full_name.strip(),
        role="user",
        is_active=True,
        consent_model=False,
        consent_therapist=False,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    # Use FastAPI BackgroundTasks — more reliable than asyncio.create_task
    background_tasks.add_task(_send_welcome, user.email, user.full_name)

    log_event("REGISTER", user.id, "user", ip=request.client.host if request.client else None)
    access = create_access_token({"sub": user.id, "role": user.role})
    _set_auth_cookie(response, access)
    return TokenOut(
        access_token=access,
        role=user.role,
        user_id=user.id,
        full_name=user.full_name,
    )


@router.post("/login", response_model=TokenOut)
async def login(
    response: Response,
    form: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
):
    email = form.username.strip().lower()
    result = await db.execute(
        select(User).where(func.lower(User.email) == email)
    )
    user   = result.scalar_one_or_none()
    if not user or not verify_password(form.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account has been deactivated")

    user.last_login = datetime.now(timezone.utc)
    await db.commit()

    log_event("LOGIN", user.id, user.role)
    access = create_access_token({"sub": user.id, "role": user.role})
    _set_auth_cookie(response, access)
    return TokenOut(
        access_token=access,
        role=user.role,
        user_id=user.id,
        full_name=user.full_name,
    )


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    token: str | None = Depends(oauth2_scheme),
):
    raw_token = token or request.cookies.get(COOKIE_NAME)
    if raw_token:
        try:
            payload = decode_token(raw_token)
            if payload.get("jti") and payload.get("exp"):
                revoke_token(payload["jti"], float(payload["exp"]))
        except JWTError:
            pass
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"status": "logged_out"}


@router.get("/me")
async def me(current_user: User = Depends(get_current_user)):
    return {
        "user_id": current_user.id,
        "email": current_user.email,
        "full_name": current_user.full_name,
        "role": current_user.role,
        "intake_completed": current_user.intake_completed,
    }