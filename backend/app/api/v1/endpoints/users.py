"""app/api/v1/endpoints/users.py"""
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session
from app.core.dependencies import get_current_user, require_admin
from app.db import crud_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.user import PreferencesUpdate, UserCreate, UserResponse, UserUpdate

router = APIRouter(prefix="/users", tags=["User Management"])


@router.get("/me/preferences")
async def get_my_preferences(
    current_user: User = Depends(get_current_user),
):
    return current_user.Preferences or {}


@router.put("/me/preferences")
async def update_my_preferences(
    payload: PreferencesUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    user = db.merge(current_user)
    existing = dict(user.Preferences or {})
    existing.update(payload.preferences)
    user.Preferences = existing
    db.commit()

    from app.core.cache import delete_user_cache
    delete_user_cache(user.Email)

    return user.Preferences


@router.get("/", response_model=list[UserResponse])
async def list_users(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    return crud_user.get_all(db, skip=skip, limit=limit)


@router.post("/", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    existing = crud_user.get_by_email(db, payload.Email)
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"User with email '{payload.Email}' already exists.")
    user = crud_user.create(db, email=payload.Email, name=payload.Name, role=payload.Role, password=payload.Password)
    return user


@router.get("/{user_id}", response_model=UserResponse)
async def get_user(
    user_id: str,
    db: Session = Depends(get_db),
    _: User = Depends(require_admin),
):
    user = crud_user.get_by_id(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    return user


@router.patch("/{user_id}", response_model=UserResponse)
async def update_user(
    user_id: str,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    user = crud_user.get_by_id(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")
    if payload.Role:
        crud_user.update_role(db, user_id, payload.Role)
    if payload.IsActive is False:
        crud_user.deactivate(db, user_id)
    elif payload.IsActive is True:
        user.IsActive = True
    if payload.Name:
        user.Name = payload.Name
    db.commit()
    db.refresh(user)
    
    # Invalidate cache
    from app.core.cache import delete_user_cache
    delete_user_cache(user.Email)
    
    return user


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def deactivate_user(
    user_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if user_id == current_user.Id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot deactivate your own account.")
    result = crud_user.deactivate(db, user_id)
    if not result:
        raise HTTPException(status_code=404, detail="User not found.")
        
    # Invalidate cache
    from app.core.cache import delete_user_cache
    delete_user_cache(result.Email)
