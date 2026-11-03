"""app/core/cache.py"""
from __future__ import annotations
import json
import logging
from typing import Optional
from datetime import datetime
import redis

from app.core.config import settings
from app.models.user import User, UserRole

log = logging.getLogger(__name__)

# Initialize redis client from celery url connection string
try:
    redis_client = redis.Redis.from_url(settings.CELERY_BROKER_URL, decode_responses=True)
except Exception as e:
    log.error("Failed to initialize Redis client for user caching: %s", e)
    redis_client = None

CACHE_TTL_SECONDS = 3600  # Cache user details for 1 hour


def serialize_user(user: User) -> str:
    """Serialize User ORM instance to a JSON string."""
    role_val = user.Role.value if hasattr(user.Role, "value") else str(user.Role)
    return json.dumps({
        "Id": user.Id,
        "Email": user.Email,
        "Name": user.Name,
        "Role": role_val,
        "PasswordHash": user.PasswordHash,
        "IsActive": user.IsActive,
        "CreatedAt": user.CreatedAt.isoformat() if hasattr(user.CreatedAt, "isoformat") else str(user.CreatedAt),
        "UpdatedAt": user.UpdatedAt.isoformat() if hasattr(user.UpdatedAt, "isoformat") else str(user.UpdatedAt),
    })


def deserialize_user(data_str: str) -> User:
    """Deserialize JSON string back to a User ORM instance."""
    d = json.loads(data_str)
    role_val = d.get("Role")
    role = UserRole(role_val) if role_val else UserRole.uploader
    
    created_at = None
    if d.get("CreatedAt"):
        try:
            created_at = datetime.fromisoformat(d["CreatedAt"])
        except ValueError:
            pass
            
    updated_at = None
    if d.get("UpdatedAt"):
        try:
            updated_at = datetime.fromisoformat(d["UpdatedAt"])
        except ValueError:
            pass

    return User(
        Id=d.get("Id"),
        Email=d.get("Email"),
        Name=d.get("Name"),
        Role=role,
        PasswordHash=d.get("PasswordHash"),
        IsActive=d.get("IsActive", True),
        CreatedAt=created_at,
        UpdatedAt=updated_at,
    )


def get_cached_user(email: str) -> Optional[User]:
    """Retrieve user from Redis cache."""
    if not redis_client or not email:
        return None
    try:
        val = redis_client.get(f"user:profile:{email}")
        if val:
            return deserialize_user(val)
    except Exception as e:
        log.warning("Redis get_cached_user exception: %s", e)
    return None


def set_cached_user(user: User) -> None:
    """Write user details into Redis cache with TTL."""
    if not redis_client or not user or not user.Email:
        return
    try:
        val = serialize_user(user)
        redis_client.setex(f"user:profile:{user.Email}", CACHE_TTL_SECONDS, val)
    except Exception as e:
        log.warning("Redis set_cached_user exception: %s", e)


def delete_user_cache(email: str) -> None:
    """Remove user details from Redis cache."""
    if not redis_client or not email:
        return
    try:
        redis_client.delete(f"user:profile:{email}")
    except Exception as e:
        log.warning("Redis delete_user_cache exception: %s", e)
