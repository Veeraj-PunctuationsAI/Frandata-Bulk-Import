"""
app/db/crud_user.py
Database helpers for FitUsers.
"""
from __future__ import annotations
from typing import Optional
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.security import hash_password
from app.db.session import retry_read
from app.models.user import User, UserRole


def get_by_email(db: Session, email: str) -> Optional[User]:
    # Retried on a dropped connection: this backs login and every authenticated request.
    return retry_read(
        db, lambda: db.execute(select(User).where(User.Email == email)).scalar_one_or_none()
    )


def get_by_id(db: Session, user_id: str) -> Optional[User]:
    return retry_read(
        db, lambda: db.execute(select(User).where(User.Id == user_id)).scalar_one_or_none()
    )


def get_all(db: Session, skip: int = 0, limit: int = 100) -> list[User]:
    result = db.execute(
        select(User).order_by(User.CreatedAt.desc()).offset(skip).limit(limit)
    )
    return list(result.scalars().all())


def create(
    db: Session,
    email: str,
    name: str,
    role: UserRole,
    password: str,
) -> User:
    user = User(
        Email=email,
        Name=name,
        Role=role,
        PasswordHash=hash_password(password),
        IsActive=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def update_role(db: Session, user_id: str, role: UserRole) -> Optional[User]:
    user = get_by_id(db, user_id)
    if user:
        user.Role = role
        db.commit()
        db.refresh(user)
    return user


def deactivate(db: Session, user_id: str) -> Optional[User]:
    user = get_by_id(db, user_id)
    if user:
        user.IsActive = False
        db.commit()
    return user


def ensure_admin_exists(db: Session, email: str, name: str, password: str) -> User:
    user = get_by_email(db, email)
    if not user:
        user = create(db, email, name, UserRole.admin, password)
    return user
