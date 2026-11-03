"""
app/core/logging.py
────────────────────
Structured JSON logging via structlog.
"""
from __future__ import annotations

import logging
import sys

import structlog
from app.core.config import settings


def configure_logging() -> None:
    import os
    level_str = "DEBUG" if not settings.IS_PRODUCTION else "INFO"
    
    # Check if a custom LOG_LEVEL environment variable is set
    env_level = os.getenv("LOG_LEVEL")
    if env_level:
        level_str = env_level
    else:
        # Respect celery or other CLI loglevel argument
        for i, arg in enumerate(sys.argv):
            if arg.startswith("--loglevel="):
                level_str = arg.split("=", 1)[1]
                break
            elif arg in ("--loglevel", "-l") and i + 1 < len(sys.argv):
                level_str = sys.argv[i + 1]
                break

    log_level = getattr(logging, level_str.upper(), logging.INFO)

    shared_processors = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
    ]

    if settings.IS_PRODUCTION:
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer()

    structlog.configure(
        processors=shared_processors + [
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        processor=renderer,
        foreign_pre_chain=shared_processors,
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers = [handler]
    root_logger.setLevel(log_level)

    # Quiet noisy libraries
    for lib in ("sqlalchemy.engine",):
        logging.getLogger(lib).setLevel(logging.WARNING)

    # Ensure uvicorn access logs are always visible
    logging.getLogger("uvicorn.access").setLevel(logging.INFO)


def get_logger(name: str = __name__):
    return structlog.get_logger(name)
