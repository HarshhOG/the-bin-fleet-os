from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
from typing import Callable

from fastapi import Depends, HTTPException, Header, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_db
from app.models.tenant import User

bearer_scheme = HTTPBearer(auto_error=False)

ADMIN_ROLE_CODES = frozenset({"SUPER_ADMIN", "ADMIN", "TENANT_ADMIN"})


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt, expected_hex = stored_hash.split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
        return hmac.compare_digest(dk.hex(), expected_hex)
    except ValueError:
        return False


def create_access_token(
    *,
    user_id: str,
    tenant_id: str,
    employee_id: str | None,
    team_id: str | None = None,
    vendor_id: str | None = None,
    email: str,
    roles: list[str],
    permissions: list[str],
    token_version: int = 1,
) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "tenant_id": tenant_id,
        "employee_id": employee_id,
        "team_id": team_id,
        "vendor_id": vendor_id,
        "email": email,
        "roles": roles,
        "permissions": permissions,
        "tv": token_version,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)).timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


@dataclass(frozen=True)
class CurrentUser:
    user_id: str
    tenant_id: str
    employee_id: str | None
    team_id: str | None
    vendor_id: str | None
    email: str
    roles: tuple[str, ...]
    permissions: frozenset[str]

    @property
    def is_super_admin(self) -> bool:
        return "SUPER_ADMIN" in self.roles

    @property
    def is_admin(self) -> bool:
        return bool(set(self.roles) & ADMIN_ROLE_CODES)

    @property
    def is_vendor(self) -> bool:
        return "VENDOR" in self.roles and not self.is_admin

    def has_permission(self, permission_code: str) -> bool:
        if self.is_admin:
            return True
        return permission_code in self.permissions


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    x_tenant_id: str | None = Header(default=None, alias="X-Tenant-ID"),
    db: Session = Depends(get_db),
) -> CurrentUser:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
    except JWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token") from exc

    token_tenant_id = payload.get("tenant_id")
    if x_tenant_id and token_tenant_id != x_tenant_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant mismatch")

    user_id = str(payload.get("sub") or "")
    row = db.execute(
        select(User.status, User.deleted_at, User.token_version).where(
            User.id == user_id,
            User.tenant_id == str(token_tenant_id),
        )
    ).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account no longer active")
    user_status, deleted_at, db_token_version = row
    if deleted_at is not None or user_status != "ACTIVE":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account deactivated or suspended")
    token_tv = payload.get("tv")
    effective_tv = int(token_tv) if token_tv is not None else 1
    if effective_tv != db_token_version:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session revoked; please sign in again")

    return CurrentUser(
        user_id=user_id,
        tenant_id=str(token_tenant_id),
        employee_id=payload.get("employee_id"),
        team_id=payload.get("team_id"),
        vendor_id=payload.get("vendor_id"),
        email=str(payload.get("email", "")),
        roles=tuple(payload.get("roles", [])),
        permissions=frozenset(payload.get("permissions", [])),
    )


def require_permission(permission_code: str) -> Callable[[CurrentUser], CurrentUser]:
    def _checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not user.has_permission(permission_code):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing required permission: {permission_code}",
            )
        return user

    return _checker


def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin or Super Admin privileges required",
        )
    return user


def assert_vendor_scope(user: CurrentUser, vendor_id: str | None) -> None:
    if user.is_vendor and user.vendor_id != vendor_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Vendor users can only access their own vendor records",
        )
