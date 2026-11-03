"""
app/db/session.py
─────────────────
Sync SQLAlchemy engine and session for MSSQL.
"""
import time
import random
import threading
import structlog
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase, Session
from sqlalchemy.exc import DBAPIError

from app.core.config import settings

logger = structlog.get_logger(__name__)

# ── Transient error detection ─────────────────────────────────────────────────
# SQLSTATE codes and message fragments that indicate a dropped TCP connection.
# These are safe to retry — the operation never reached the server, or the
# server rolled back automatically on disconnect.
_RETRYABLE_SQLSTATES = frozenset({"08S01", "08001", "08003", "08006", "HYT00","HY000"})
# Error code 0x68 == 104 == ECONNRESET; 0x271D == 10013 (socket closed)
_RETRYABLE_MSG_FRAGMENTS = ("TCP Provider", "Error code 0x68", "Error code 0x271D",
                             "communication link failure", "connection was reset")


def _is_retryable_db_error(exc: Exception) -> bool:
    """Return True for transient TCP / connection-reset errors that are safe to retry."""
    orig = getattr(exc, "orig", exc)
    args = getattr(orig, "args", ())
    if not args:
        return False
    # pyodbc: args[0] is the SQLSTATE, args[1] is the message
    state = str(args[0]).strip()
    if state in _RETRYABLE_SQLSTATES:
        return True
    # Fallback: scan the full message for known fragments
    full_msg = " ".join(str(a) for a in args).lower()
    return any(frag.lower() in full_msg for frag in _RETRYABLE_MSG_FRAGMENTS)


engine = create_engine(
    settings.DATABASE_URL,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_pre_ping=True,
    pool_recycle=120,          # age-based; keeps every pooled socket well under Azure's 4-min LB idle timeout
    pool_use_lifo=True,        # reuse the hottest connection; surplus ones go idle and age out instead of
                               # being touched round-robin (which keeps a pool of half-dead sockets alive)
    pool_timeout=settings.DB_POOL_TIMEOUT,
    echo=not settings.IS_PRODUCTION,
)

# Dispose any connections inherited from the parent process after fork.
# Without this, forked workers share OS-level socket file descriptors with
# the parent and with each other — leading to "connection busy" errors when
# two workers accidentally write on the same socket.
import os as _os
if hasattr(_os, "register_at_fork"):
    _os.register_at_fork(after_in_child=engine.dispose)


@event.listens_for(engine, "handle_error")
def handle_stale_connection(context):
    """
    Treat pyodbc 08S01 / TCP transport errors as disconnects so SQLAlchemy
    invalidates the connection and the pool issues a fresh one on the next
    checkout.  Without this, pool_pre_ping cannot catch connections killed
    by Azure's load-balancer idle timeout.
    """
    if context.original_exception and _is_retryable_db_error(context.original_exception):
        context.is_disconnect = True

# ── Connection age / idle telemetry ───────────────────────────────────────────
# Lets the logs answer "were these resets on old idle sockets (-> shorten
# pool_recycle) or on brand-new ones (-> network / gateway problem)?".
_tls = threading.local()


@event.listens_for(engine, "connect")
def _on_connect(dbapi_conn, record):
    record.info["created_at"] = time.monotonic()


@event.listens_for(engine, "checkin")
def _on_checkin(dbapi_conn, record):
    record.info["last_checkin"] = time.monotonic()


@event.listens_for(engine, "checkout")
def _on_checkout(dbapi_conn, record, proxy):
    now = time.monotonic()
    created = record.info.get("created_at", now)
    _tls.last_checkout = {
        "conn_age_s": round(now - created, 1),
        "conn_idle_s": round(now - record.info.get("last_checkin", created), 1),
    }


SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


class Base(DeclarativeBase):
    pass


from contextlib import contextmanager


def _get_verified_session(max_retries: int = 4) -> Session:
    """
    Return a SessionLocal() whose underlying connection answered a SELECT 1.

    On a transient TCP reset the failed connection is already invalidated by
    `handle_stale_connection` (SQLAlchemy also marks every older pooled
    connection stale), so simply retrying checks out a fresh socket.  We
    deliberately do NOT call engine.dispose() here: it is redundant, and with
    several request threads per worker it makes every one of them open brand-new
    ActiveDirectoryPassword logins at the same moment, which is exactly when
    Azure resets connections.
    """
    for attempt in range(max_retries):
        db = SessionLocal()
        try:
            db.execute(text("SELECT 1")).close()
            return db
        except Exception as exc:
            db.close()
            if not _is_retryable_db_error(exc) or attempt == max_retries - 1:
                raise
            logger.warning(
                "db.stale_connection_on_checkout",
                attempt=attempt + 1,
                max_retries=max_retries,
                error=str(exc),
                **getattr(_tls, "last_checkout", {}),
            )
            # Short exponential backoff with jitter; this runs in a request
            # thread so keep the worst case ~1.5s in total.
            time.sleep((0.2 * (2 ** attempt)) + random.uniform(0, 0.2))
    raise RuntimeError("unreachable")  # pragma: no cover


def retry_read(db: Session, fn, attempts: int = 3):
    """
    Run a READ-ONLY callable that uses `db`, retrying if the connection is dropped
    mid-query (the gap between the checkout `SELECT 1` and the real query).

    On a retryable error the session is rolled back — the failed connection was already
    invalidated by `handle_stale_connection`, so the next query checks out a fresh one —
    and `fn` runs again. Only use for idempotent reads; never wrap writes.
    """
    for attempt in range(attempts):
        try:
            return fn()
        except DBAPIError as exc:
            if not _is_retryable_db_error(exc) or attempt == attempts - 1:
                raise
            logger.warning(
                "db.read_retry",
                attempt=attempt + 1,
                max_attempts=attempts,
                error=str(exc),
            )
            db.rollback()
            time.sleep((0.3 * (2 ** attempt)) + random.uniform(0, 0.2))


@contextmanager
def db_session():
    """
    Context-manager for Celery tasks and service code.
    Connection is verified live before being handed to the caller.
    """
    db = _get_verified_session()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_db():
    """
    FastAPI dependency that yields a verified DB session.

    Retry logic runs BEFORE yield — safe w.r.t. generator protocol
    (generator.throw() is never called during the retry loop).
    After yield the session is single-use; if the connection dies
    mid-request the exception propagates normally.
    """
    db = _get_verified_session()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
