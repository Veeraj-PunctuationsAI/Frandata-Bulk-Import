"""
migrate_schema_perf.py
──────────────────────
One-shot Python migration script.

Run from the backend directory:
    python migrate_schema_perf.py

What it does:
  1. Creates 4 lookup tables (FitMatchTypes, FitOutcomes, FitReviewStatuses, FitFileTypes)
     and seeds them with enum values.
  2. Adds 5 new integer columns to FitRecords (MatchTypeId, OutcomeId, ReviewStatusId,
     FileTypeId, BrandId).
  3. Back-fills the new columns from existing string values in batches of 5,000 rows.
  4. Creates composite covering indexes for the hot query paths.
  5. Adds FK constraints.
"""
from __future__ import annotations

import sys
import time

# ── Bootstrap the app settings (reads .env) ──────────────────────────────────
sys.path.insert(0, ".")
from app.core.config import settings
from sqlalchemy import create_engine, text

P = settings.TABLE_PREFIX   # "Fit" by default
engine = create_engine(settings.DATABASE_URL, echo=False)

BATCH = 5_000


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def run(conn, sql: str, params: dict | None = None):
    if params:
        conn.execute(text(sql), params)
    else:
        conn.execute(text(sql))


def table_exists(conn, table_name: str) -> bool:
    row = conn.execute(text(
        "SELECT COUNT(1) FROM INFORMATION_SCHEMA.TABLES "
        "WHERE TABLE_NAME = :t"
    ), {"t": table_name}).scalar()
    return bool(row)


def column_exists(conn, table_name: str, column_name: str) -> bool:
    row = conn.execute(text(
        "SELECT COUNT(1) FROM INFORMATION_SCHEMA.COLUMNS "
        "WHERE TABLE_NAME = :t AND COLUMN_NAME = :c"
    ), {"t": table_name, "c": column_name}).scalar()
    return bool(row)


def index_exists(conn, index_name: str) -> bool:
    row = conn.execute(text(
        "SELECT COUNT(1) FROM sys.indexes WHERE name = :n"
    ), {"n": index_name}).scalar()
    return bool(row)


def fk_exists(conn, fk_name: str) -> bool:
    row = conn.execute(text(
        "SELECT COUNT(1) FROM sys.foreign_keys WHERE name = :n"
    ), {"n": fk_name}).scalar()
    return bool(row)


# ─────────────────────────────────────────────────────────────────────────────
# Step 1 — Lookup Tables
# ─────────────────────────────────────────────────────────────────────────────

LOOKUP_TABLES = {
    f"{P}MatchTypes": [
        (1, "exact_match"),
        (2, "normalized_match"),
        (3, "fuzzy_match"),
        (4, "ai_resolved"),
        (5, "need_review"),
        (6, "new_record"),
        (7, "db_only"),
    ],
    f"{P}Outcomes": [
        (1,  "existing_unit_existing_franchisee"),
        (2,  "existing_unit_new_franchisee"),
        (3,  "new_unit_existing_franchisee"),
        (4,  "new_unit_new_franchisee"),
        (5,  "review"),
        (6,  "hq_existing_address"),
        (7,  "hq_new_address"),
        (8,  "updated_phone"),
        (9,  "updated_contact"),
        (10, "new_contact"),
        (11, "existing_contact_updated"),
        (12, "db_only"),
    ],
    f"{P}ReviewStatuses": [
        (1, "pending"),
        (2, "approved"),
        (3, "rejected"),
        (4, "skipped"),
        (5, "applied"),
        (6, "completed")
    ],
    f"{P}FileTypes": [
        (1, "unit_address"),
        (2, "hq_address"),
        (3, "partial_update"),
    ],
}


def create_lookup_tables(conn):
    for tbl, rows in LOOKUP_TABLES.items():
        if table_exists(conn, tbl):
            print(f"  [SKIP] {tbl} already exists")
            continue
        run(conn, f"""
            CREATE TABLE [{tbl}] (
                Id   TINYINT       NOT NULL CONSTRAINT PK_{tbl} PRIMARY KEY,
                Name VARCHAR(80)   NOT NULL CONSTRAINT UQ_{tbl}_Name UNIQUE
            )
        """)
        for row_id, name in rows:
            run(conn, f"INSERT INTO [{tbl}] (Id, Name) VALUES (:i, :n)",
                {"i": row_id, "n": name})
        print(f"  [OK]   {tbl} created & seeded ({len(rows)} rows)")


# ─────────────────────────────────────────────────────────────────────────────
# Step 2 — Add New Columns to FitRecords
# ─────────────────────────────────────────────────────────────────────────────

NEW_COLUMNS = [
    ("MatchTypeId",    "TINYINT"),
    ("OutcomeId",      "TINYINT"),
    ("ReviewStatusId", "TINYINT"),
    ("FileTypeId",     "TINYINT"),
    ("BrandId",        "BIGINT"),
]

RECORDS_TABLE = f"{P}Records"


def add_columns(conn):
    for col, dtype in NEW_COLUMNS:
        if column_exists(conn, RECORDS_TABLE, col):
            print(f"  [SKIP] Column {col} already exists")
        else:
            run(conn, f"ALTER TABLE [{RECORDS_TABLE}] ADD [{col}] {dtype} NULL")
            print(f"  [OK]   Column {col} ({dtype}) added")

    # Also check/add FileTypeId to LocalBrands table
    if column_exists(conn, f"{P}LocalBrands", "FileTypeId"):
        print("  [SKIP] Column FileTypeId already exists on LocalBrands")
    else:
        run(conn, f"ALTER TABLE [{P}LocalBrands] ADD [FileTypeId] TINYINT NULL")
        print("  [OK]   Column FileTypeId added to LocalBrands")



# ─────────────────────────────────────────────────────────────────────────────
# Step 3 — Back-fill in batches
# ─────────────────────────────────────────────────────────────────────────────

def backfill(conn):
    max_id = conn.execute(text(f"SELECT ISNULL(MAX(Id), 0) FROM [{RECORDS_TABLE}]")).scalar()
    if max_id == 0:
        print("  [SKIP] FitRecords is empty — nothing to back-fill")
        return

    total_batches = (max_id // BATCH) + 1
    print(f"  Back-filling {max_id:,} rows in batches of {BATCH:,} ({total_batches} batches)...")

    BRANDS_TABLE = f"{P}LocalBrands"

    for lo in range(1, max_id + 1, BATCH):
        hi = lo + BATCH - 1
        t0 = time.time()
        run(conn, f"""
            UPDATE r
            SET
                r.MatchTypeId    = mt.Id,
                r.OutcomeId      = CASE
                    WHEN r.Outcome IS NULL THEN NULL
                    ELSE (SELECT o.Id FROM [{P}Outcomes] o WHERE o.Name = r.Outcome)
                END,
                r.ReviewStatusId = rs.Id,
                r.FileTypeId     = CASE
                    WHEN r.FileType IS NULL THEN NULL
                    ELSE (SELECT ft.Id FROM [{P}FileTypes] ft WHERE ft.Name = r.FileType)
                END,
                r.BrandId        = lb.Id
            FROM [{RECORDS_TABLE}] r
            LEFT JOIN [{P}MatchTypes]    mt ON mt.Name = r.MatchType
            LEFT JOIN [{P}ReviewStatuses] rs ON rs.Name = r.ReviewStatus
            LEFT JOIN [{P}LocalBrands]   lb ON lb.BrandName = r.BrandName
                                            AND lb.FileType  = r.FileType
            WHERE r.Id BETWEEN :lo AND :hi
        """, {"lo": lo, "hi": hi})
        elapsed = time.time() - t0
        batch_num = (lo // BATCH) + 1
        print(f"    Batch {batch_num}/{total_batches} (Id {lo:,}–{hi:,}) done in {elapsed:.1f}s")

    print("  [OK] Back-fill complete")


# ─────────────────────────────────────────────────────────────────────────────
# Step 4 — Create Indexes
# ─────────────────────────────────────────────────────────────────────────────

INDEXES = [
    (
        f"IX_{P}Records_ProjectId_ReviewStatusId",
        f"CREATE INDEX [IX_{P}Records_ProjectId_ReviewStatusId] "
        f"ON [{RECORDS_TABLE}] (ProjectId, ReviewStatusId) "
        f"INCLUDE (MatchTypeId, OutcomeId)",
    ),
    (
        f"IX_{P}Records_ProjectId_MatchTypeId_ReviewStatusId",
        f"CREATE INDEX [IX_{P}Records_ProjectId_MatchTypeId_ReviewStatusId] "
        f"ON [{RECORDS_TABLE}] (ProjectId, MatchTypeId, ReviewStatusId)",
    ),
    (
        f"IX_{P}Records_BrandId_FileTypeId",
        f"CREATE INDEX [IX_{P}Records_BrandId_FileTypeId] "
        f"ON [{RECORDS_TABLE}] (BrandId, FileTypeId)",
    ),
    (
        f"IX_{P}Records_ProjectId_Fruns",
        f"CREATE INDEX [IX_{P}Records_ProjectId_Fruns] "
        f"ON [{RECORDS_TABLE}] (ProjectId, Fruns) "
        f"WHERE Fruns IS NOT NULL",
    ),
]


def create_indexes(conn):
    for name, ddl in INDEXES:
        if index_exists(conn, name):
            print(f"  [SKIP] Index {name} already exists")
        else:
            run(conn, ddl)
            print(f"  [OK]   Index {name} created")


# ─────────────────────────────────────────────────────────────────────────────
# Step 5 — FK Constraints
# ─────────────────────────────────────────────────────────────────────────────

FKS = [
    (
        f"FK_{P}Records_MatchTypeId",
        f"ALTER TABLE [{RECORDS_TABLE}] ADD CONSTRAINT [FK_{P}Records_MatchTypeId] "
        f"FOREIGN KEY (MatchTypeId) REFERENCES [{P}MatchTypes](Id)",
    ),
    (
        f"FK_{P}Records_OutcomeId",
        f"ALTER TABLE [{RECORDS_TABLE}] ADD CONSTRAINT [FK_{P}Records_OutcomeId] "
        f"FOREIGN KEY (OutcomeId) REFERENCES [{P}Outcomes](Id)",
    ),
    (
        f"FK_{P}Records_ReviewStatusId",
        f"ALTER TABLE [{RECORDS_TABLE}] ADD CONSTRAINT [FK_{P}Records_ReviewStatusId] "
        f"FOREIGN KEY (ReviewStatusId) REFERENCES [{P}ReviewStatuses](Id)",
    ),
    (
        f"FK_{P}Records_FileTypeId",
        f"ALTER TABLE [{RECORDS_TABLE}] ADD CONSTRAINT [FK_{P}Records_FileTypeId] "
        f"FOREIGN KEY (FileTypeId) REFERENCES [{P}FileTypes](Id)",
    ),
    (
        f"FK_{P}Records_BrandId",
        f"ALTER TABLE [{RECORDS_TABLE}] ADD CONSTRAINT [FK_{P}Records_BrandId] "
        f"FOREIGN KEY (BrandId) REFERENCES [{P}LocalBrands](Id)",
    ),
]


def add_fk_constraints(conn):
    for name, ddl in FKS:
        if fk_exists(conn, name):
            print(f"  [SKIP] FK {name} already exists")
        else:
            run(conn, ddl)
            print(f"  [OK]   FK {name} added")


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("FranData Import Tool — Schema Performance Migration")
    print("=" * 60)

    with engine.begin() as conn:
        if column_exists(conn, RECORDS_TABLE, "MatchTypeId") and not column_exists(conn, RECORDS_TABLE, "MatchType"):
            print("\nMigration already successfully completed and old string columns dropped.")
            print("Nothing to do.")
            print("=" * 60)
            return

        print("\n[1/5] Creating lookup tables...")
        create_lookup_tables(conn)

        print("\n[2/5] Adding new integer columns to FitRecords...")
        add_columns(conn)

    # Back-fill in its own transaction per batch (autocommit each loop)
    print("\n[3/5] Back-filling existing rows...")
    with engine.connect() as conn:
        conn.execution_options(isolation_level="READ_COMMITTED")
        max_id = conn.execute(text(f"SELECT ISNULL(MAX(Id), 0) FROM [{RECORDS_TABLE}]")).scalar()
        if max_id == 0:
            print("  [SKIP] No rows to back-fill")
        else:
            total_batches = (max_id // BATCH) + 1
            BRANDS_TABLE = f"{P}LocalBrands"
            print(f"  Back-filling up to {max_id:,} rows in batches of {BATCH:,} ({total_batches} batches)...")
            for lo in range(1, max_id + 1, BATCH):
                hi = lo + BATCH - 1
                t0 = time.time()
                conn.execute(text(f"""
                    UPDATE r
                    SET
                        r.MatchTypeId    = mt.Id,
                        r.OutcomeId      = (SELECT o.Id FROM [{P}Outcomes] o WHERE o.Name = r.Outcome),
                        r.ReviewStatusId = rs.Id,
                        r.FileTypeId     = (SELECT ft.Id FROM [{P}FileTypes] ft WHERE ft.Name = r.FileType),
                        r.BrandId        = lb.Id
                    FROM [{RECORDS_TABLE}] r
                    LEFT JOIN [{P}MatchTypes]     mt ON mt.Name = r.MatchType
                    LEFT JOIN [{P}ReviewStatuses] rs ON rs.Name = r.ReviewStatus
                    LEFT JOIN [{P}LocalBrands]    lb ON lb.BrandName = r.BrandName
                                                    AND lb.FileType  = r.FileType
                    WHERE r.Id BETWEEN :lo AND :hi
                """), {"lo": lo, "hi": hi})
                conn.commit()
                elapsed = time.time() - t0
                batch_num = (lo // BATCH) + 1
                print(f"    Batch {batch_num}/{total_batches} (Id {lo:,}–{hi:,}) committed in {elapsed:.1f}s")
        
        # Back-fill FileTypeId on LocalBrands from its FileType string column
        print("  Back-filling FileTypeId on LocalBrands...")
        if column_exists(conn, f"{P}LocalBrands", "FileType"):
            conn.execute(text(f"""
                UPDATE lb
                SET lb.FileTypeId = ft.Id
                FROM [{P}LocalBrands] lb
                JOIN [{P}FileTypes] ft ON ft.Name = lb.FileType
                WHERE lb.FileTypeId IS NULL AND lb.FileType IS NOT NULL;
            """))
            conn.commit()
            print("  [OK]   FileTypeId backfilled on LocalBrands")
        else:
            print("  [SKIP] FileType string column not found on LocalBrands; skipping backfill on LocalBrands.")
            
    print("  [OK] Back-fill complete")


    with engine.begin() as conn:
        print("\n[4/5] Creating composite indexes...")
        create_indexes(conn)

        print("\n[5/5] Adding FK constraints...")
        add_fk_constraints(conn)

    print("\n" + "=" * 60)
    print("Migration complete.")
    print("Next step: verify data, then run the DROP COLUMN script")
    print("  to remove the old string columns (MatchType, Outcome,")
    print("  ReviewStatus, FileType, BrandName) from FitRecords.")
    print("=" * 60)


if __name__ == "__main__":
    main()
