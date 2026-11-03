import time
import structlog
from app.db.session import SessionLocal, _is_retryable_db_error

logger = structlog.get_logger(__name__)

def _db_run(fn, *, max_retries: int = 3, retry_delay: float = 2.0):
    """
    Open a fresh session, call fn(db), commit, and always close.
    Rolls back on any exception and retries up to max_retries times on
    transient TCP / connection-reset errors (08S01, ECONNRESET, etc.)
    that can occur when Azure's load-balancer drops an idle connection.
    """
    last_exc: Exception | None = None
    for attempt in range(max_retries):
        db = SessionLocal()
        try:
            result = fn(db)
            db.commit()
            return result
        except Exception as exc:
            db.rollback()
            if _is_retryable_db_error(exc) and attempt < max_retries - 1:
                logger.warning(
                    "_db_run.retrying_transient_error",
                    attempt=attempt + 1,
                    max_retries=max_retries,
                    error=str(exc),
                )
                last_exc = exc
                time.sleep(retry_delay * (attempt + 1))
                continue
            raise
        finally:
            db.close()
    raise last_exc
