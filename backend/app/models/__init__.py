"""
app/models/__init__.py
Import all models here so Alembic autogenerate picks them up.
"""
from app.models.user import User, UserRole  # noqa: F401
from app.models.project import (  # noqa: F401
    Project, Record,
    FileType, MatchType, ProjectStatus, ReviewStatus,
    MatchTypeLookup, OutcomeLookup, ReviewStatusLookup, FileTypeLookup,
)
from app.models.record_types import (  # noqa: F401
    UnitRecord, UnitCandidateRecord,
    PartialRecord, PartialCandidateRecord,
)
from app.models.brand import LocalBrand  # noqa: F401
from app.models.audit import (  # noqa: F401
    SystemSetting,
)
from app.models.logs import SystemLog, EntityChangeLog  # noqa: F401
# from app.models.task import CeleryTask  # noqa: F401
from app.models.existing_data import *

from app.models.task import CeleryTask  # noqa: F401