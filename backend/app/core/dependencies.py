"""app/core/dependencies.py"""
from __future__ import annotations
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError
from sqlalchemy.orm import Session
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.user import User, UserRole
from app.db import crud_user

bearer_scheme = HTTPBearer()


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    token = credentials.credentials
    try:
        payload = decode_access_token(token)
        email: str = payload.get("sub")
        if not email:
            raise ValueError("no subject")
    except (JWTError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Try fetching user from Redis cache first to avoid redundant DB queries
    from app.core.cache import get_cached_user, set_cached_user
    user = get_cached_user(email)
    if not user:
        user = crud_user.get_by_email(db, email)
        if user:
            set_cached_user(user)

    if not user or not user.IsActive:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found or inactive.")
    return user


def _require_role(*roles: UserRole):
    async def dependency(current_user: User = Depends(get_current_user)) -> User:
        if current_user.Role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Required role(s): {[r.value for r in roles]}.",
            )
        return current_user
    return dependency


require_uploader = _require_role(UserRole.uploader, UserRole.reviewer, UserRole.admin)
require_reviewer = _require_role(UserRole.reviewer, UserRole.admin)
require_admin = _require_role(UserRole.admin)
