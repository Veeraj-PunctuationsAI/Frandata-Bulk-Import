"""
Validation & Import sheet - helper-level import rules:
  VI-036 rows without any address skipped        (_import_staging._group_address_rows_incremental)
  VI-037 embedded header rows dropped            (_task_helpers._parse_file_duckdb)
  VI-038 rows merged by brand/company/address    (_import_staging)
  VI-039 contact separators                      (_import_staging._merge_group_rows)
  VI-040 _duckdb_dedup on PascalCase columns     (DEFECT)
  VI-047 HQ-phone leader/follower chunking       (app/matching/hq_phone.py)
  VI-052 RuleResult -> MatchType mapping         (_task_helpers._result_to_match_type)
"""
from __future__ import annotations

import io
import json
import shutil

import duckdb
import openpyxl
import pytest

from app.enums import FileType, MatchPass, MatchType, Outcome
from app.matching import hq_phone
from app.matching.models import RuleResult
from app.tasks._import_staging import _group_address_rows_incremental, _merge_group_rows
from app.tasks._task_helpers import _duckdb_dedup, _parse_file_duckdb, _result_to_match_type

COLS = ["BrandName", "Fruns", "UnitCompanyName", "Address1", "Address2", "City", "State",
        "Zip", "ContactName", "ContactPhone1", "_orig_idx"]


def _row(idx, contact="JOHN SMITH", **kw):
    r = {"BrandName": "PIZZA", "Fruns": "1", "UnitCompanyName": "GRAHAM LLC",
         "Address1": "100 MAIN ST", "Address2": None, "City": "SPRINGFIELD", "State": "IL",
         "Zip": "62701", "ContactName": contact, "ContactPhone1": None, "_orig_idx": idx}
    r.update(kw)
    return r


def _group(rows):
    emitted, carry = _group_address_rows_incremental(
        rows, FileType.unit_address, COLS, {}, window_end=10**9, is_last_window=True)
    assert carry == {}
    return emitted


# ── VI-036 ───────────────────────────────────────────────────────────────────

def test_VI_036_unit_row_without_any_address_is_skipped():
    out = _group([_row(1, Address1=None, Address2=None), _row(2, Address1="  ", Address2="nan")])
    assert out == []


def test_VI_036_row_with_only_address2_is_kept():
    out = _group([_row(1, Address1=None, Address2="STE 200")])
    assert len(out) == 1
    assert json.loads(out[0]["Contacts"])[0]["ContactName"] == "JOHN SMITH"


# ── VI-037 ───────────────────────────────────────────────────────────────────

def _xlsx(rows) -> bytes:
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_VI_037_embedded_header_rows_dropped():
    header = ["Fruns", "BrandName", "UnitCompanyName", "Address1", "City", "State", "Zip",
              "ContactName"]
    data = ["1", "PIZZA", "GRAHAM LLC", "100 MAIN ST", "SPRINGFIELD", "IL", "62701", "JOHN"]
    repeated = list(header)                                   # 8 cells equal column names
    two_match = ["Fruns", "BrandName", "X LLC", "1 ELM ST", "AUSTIN", "TX", "73301", "ANN"]
    con, tmp_dir, _ = _parse_file_duckdb(
        _xlsx([header, data, repeated, two_match]), "upload.xlsx", FileType.unit_address)
    try:
        rows = con.execute('SELECT "Address1" FROM raw').fetchall()
    finally:
        con.close()
        shutil.rmtree(tmp_dir, ignore_errors=True)
    # repeated header (>=3 matches) dropped; a row with only 2 matching cells is kept
    assert sorted(r[0] for r in rows) == ["1 ELM ST", "100 MAIN ST"]


# ── VI-038 ───────────────────────────────────────────────────────────────────

def test_VI_038_same_brand_company_address_merged_with_both_contacts():
    out = _group([_row(1, "JOHN SMITH", ContactPhone1="703-555-0100"),
                  _row(2, "MARY SMITH", ContactPhone1="703-555-0199")])
    assert len(out) == 1
    rec = out[0]
    assert rec["ContactName"] == "JOHN SMITH / MARY SMITH"
    contacts = json.loads(rec["Contacts"])
    assert [(c["ContactName"], c["ContactPhone1"]) for c in contacts] == [
        ("JOHN SMITH", "703-555-0100"), ("MARY SMITH", "703-555-0199")]
    assert rec["_orig_idx"] == 1


def test_VI_038_key_match_is_case_and_space_insensitive():
    out = _group([_row(1, "JOHN SMITH"), _row(2, "MARY SMITH", Address1=" 100 main st ")])
    assert len(out) == 1


def test_VI_038_different_address_or_company_not_merged():
    out = _group([_row(1, "JOHN SMITH"), _row(2, "MARY SMITH", Address1="900 PINE RD"),
                  _row(3, "ANN LEE", UnitCompanyName="OTHER LLC")])
    assert len(out) == 3


# ── VI-039 ───────────────────────────────────────────────────────────────────

def test_VI_039_contact_separators_split_into_six():
    merged = _merge_group_rows([_row(1, "A / B & C | D ; E and F")], COLS)
    names = [c["ContactName"] for c in json.loads(merged["Contacts"])]
    assert names == ["A", "B", "C", "D", "E", "F"]
    assert merged["ContactName"] == "A / B / C / D / E / F"


def test_VI_039_duplicate_names_across_rows_deduplicated():
    merged = _merge_group_rows([_row(1, "A / B"), _row(2, "b & C")], COLS)
    assert [c["ContactName"] for c in json.loads(merged["Contacts"])] == ["A", "B", "C"]


# ── VI-040 ───────────────────────────────────────────────────────────────────

def _dedup_con():
    con = duckdb.connect(":memory:")
    con.execute('CREATE TABLE raw ("BrandName" VARCHAR, "UnitCompanyName" VARCHAR, '
                '"Address1" VARCHAR, "City" VARCHAR, "ContactName" VARCHAR)')
    for _ in range(2):
        con.execute("INSERT INTO raw VALUES ('PIZZA', 'GRAHAM LLC', NULL, 'SPRINGFIELD', 'JOHN')")
    return con


def test_VI_040_dedup_adds_orig_idx():
    con = _dedup_con()
    _duckdb_dedup(con, FileType.unit_address)
    assert [r[0] for r in con.execute("SELECT _orig_idx FROM raw ORDER BY 1").fetchall()] == [1, 2]


@pytest.mark.xfail(
    strict=True,
    reason="DEFECT: _duckdb_dedup key columns are snake_case (brandname, address1, ...) but "
           "columns are PascalCase after the rename, so no key column is present and the "
           "dedup is a no-op.",
)
def test_VI_040_exact_duplicate_rows_collapsed():
    con = _dedup_con()
    _duckdb_dedup(con, FileType.unit_address)
    assert con.execute("SELECT COUNT(*) FROM raw").fetchone()[0] == 1


# ── VI-047 ───────────────────────────────────────────────────────────────────

def _hq_rows():
    return [
        {"_row_number": 1, "HQPhone1": "(703) 555-0100", "Address1": "", "City": "", "State": "", "Zip": ""},
        {"_row_number": 2, "HQPhone1": "703.555.0100", "Address1": "100 MAIN ST"},
        {"_row_number": 3, "HQPhone1": "1-703-555-0100", "Address1": "500 OAK AVE"},
        {"_row_number": 4, "HQPhone1": "202-555-0111", "Address1": "900 PINE RD"},
    ]


def test_VI_047_first_row_with_address_leads_and_is_processed_first():
    rows = _hq_rows()
    chunks = list(hq_phone.hq_two_phase_chunks(lambda: iter([rows]), chunk_size=100))
    order = [[r["_row_number"] for r in c] for c in chunks]
    assert order == [[2, 4], [1, 3]]          # leaders/ungrouped first, then followers
    by_rn = {r["_row_number"]: r for r in rows}
    assert by_rn[2]["_hq_leader_rn"] is None and by_rn[2]["_hq_key"] == "7035550100"
    assert by_rn[1]["_hq_leader_rn"] == 2
    assert by_rn[3]["_hq_leader_rn"] == 2
    assert "_hq_key" not in by_rn[4]           # single-member group is untagged


def test_VI_047_followers_never_precede_leader_across_chunks():
    rows = _hq_rows()
    chunks = list(hq_phone.hq_two_phase_chunks(lambda: iter([rows[:2], rows[2:]]), chunk_size=1))
    flat = [r["_row_number"] for c in chunks for r in c]
    assert flat.index(2) < flat.index(1) and flat.index(2) < flat.index(3)


@pytest.mark.parametrize("raw,key", [
    ("(703) 555-0100", "7035550100"), ("+1 703 555 0100", "7035550100"),
    (7035550100.0, "7035550100"), ("703-555-0100 x12", "7035550100"),
    ("555-0100", ""), ("0000000000", ""), (None, ""),
])
def test_VI_047_hq_phone_key_normalisation(raw, key):
    assert hq_phone.normalize_hq_phone(raw) == key


def test_VI_035_VI_047_toggle_only_for_unit_address():
    on = {"group_by_hq_phone": True}
    assert hq_phone.is_enabled(on, FileType.unit_address) is True
    assert hq_phone.is_enabled(on, FileType.hq_address) is False
    assert hq_phone.is_enabled(on, FileType.partial_update) is False
    assert hq_phone.is_enabled({}, FileType.unit_address) is False


# ── VI-052 ───────────────────────────────────────────────────────────────────

def _rr(outcome, mpass=MatchPass.RAW_EXACT, scores=None):
    return RuleResult("slug", "name", outcome, mpass, scores=scores or {})


EUEF = Outcome.EXISTING_UNIT_EXISTING_FRANCHISEE


@pytest.mark.parametrize("result,expected", [
    pytest.param(_rr(Outcome.REVIEW, MatchPass.AI_MATCH), MatchType.need_review, id="review"),
    pytest.param(_rr(Outcome.HQ_EXISTING_ADDRESS), MatchType.normalized_match, id="hq_existing"),
    pytest.param(_rr(Outcome.HQ_NEW_ADDRESS), MatchType.new_record, id="hq_new"),
    pytest.param(_rr(Outcome.NEW_UNIT_NEW_FRANCHISEE), MatchType.new_record, id="nunf"),
    pytest.param(_rr(Outcome.NEW_UNIT_EXISTING_FRANCHISEE, scores={"addr": 100}),
                 MatchType.new_record, id="nuef"),
    pytest.param(_rr(EUEF, MatchPass.AI_MATCH, {"addr": 70}), MatchType.ai_resolved, id="ai"),
    pytest.param(_rr(EUEF, MatchPass.RAW_EXACT, {"addr": 100, "company": 100}),
                 MatchType.exact_match, id="all100_raw"),
    pytest.param(_rr(EUEF, MatchPass.NORM_EXACT, {"addr": 100, "contact": 100}),
                 MatchType.normalized_match, id="all100_norm"),
    pytest.param(_rr(EUEF, MatchPass.RAW_EXACT, {"addr": 100, "company": 93}),
                 MatchType.fuzzy_match, id="else_fuzzy"),
])
def test_VI_052_result_to_match_type(result, expected):
    assert _result_to_match_type(result) == expected.value
