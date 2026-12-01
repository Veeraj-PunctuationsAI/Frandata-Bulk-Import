"""
Apply & Standards sheet - writer and batch rules
(app/services/apply/writers.py, batch.py, audit.py, app/db/crud_project.py).

Mock style follows tests/tasks/test_apply_task.py (MagicMock sessions, patched crud
helpers). Writers that issue several different SELECTs use a small FakeDB that routes
each SELECT by its ORM entity to a queue of canned results.

TC IDs: AP-001..AP-026 (AP-027/028 live in tests/api/test_rbac.py).
"""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy.dialects import mssql

from app.matching.models import A
from app.models.existing_data import (
    Address, Contact, Franchisee, FranchiseeContact, FranchiseeOffice, FranchiseeUnit, Unit,
)
from app.models.project import Record, ReviewStatus
from app.services.apply import batch as batch_mod
from app.services.apply import writers


# ── helpers ──────────────────────────────────────────────────────────────────

class _Result:
    def __init__(self, items):
        self._items = list(items)

    def scalar_one_or_none(self):
        return self._items[0] if self._items else None

    def scalar_one(self):
        return self._items[0] if self._items else 0

    def scalar(self):
        return self._items[0] if self._items else None

    def scalars(self):
        return self

    def first(self):
        return self._items[0] if self._items else None

    def all(self):
        return list(self._items)


class FakeDB:
    """Routes db.execute(select(Entity)...) to queues of canned results per entity."""

    _ids = {Address: 100, FranchiseeOffice: 200, Franchisee: 900, Contact: 500, Unit: 300}

    def __init__(self, queues: dict | None = None):
        self.queues = {k: list(v) for k, v in (queues or {}).items()}
        self.executed: list = []
        self.added: list = []
        self.commit = MagicMock()
        self.flush = MagicMock()
        self.get = MagicMock(return_value=None)
        self.begin_nested = MagicMock()

    @staticmethod
    def _entity(stmt):
        try:
            return stmt.column_descriptions[0]["entity"]
        except Exception:
            return None

    def execute(self, stmt):
        self.executed.append(stmt)
        ent = self._entity(stmt)
        q = self.queues.get(ent)
        if q:
            item = q.pop(0)
            return _Result(item if isinstance(item, list) else [item])
        return _Result([])

    def add(self, obj):
        self.added.append(obj)
        if getattr(obj, "Id", None) is None and type(obj) in self._ids:
            obj.Id = self._ids[type(obj)]

    def added_of(self, cls):
        return [o for o in self.added if isinstance(o, cls)]


def _sql(stmt) -> str:
    return str(stmt.compile(dialect=mssql.dialect(), compile_kwargs={"literal_binds": True}))


def _fr(**kw):
    base = dict(Id=1, Name="ACME LLC", Phone1=None, Phone2=None, Email=None, Website=None,
                LinkedIn=None, Ext1=None, UpdatedAt=None, StatusID=1)
    base.update(kw)
    return SimpleNamespace(**base)


def _unit(**kw):
    base = dict(Id=11, AddressID=None, UnitCompanyName="ARD INC", Phone1="703-555-0100",
                Phone2=None, Email=None, SourceId=None, SourceDate=None, Program=None,
                Ext1=None, UnitNumber=None, StartedDate=None, AgreementDate=None, POS=None,
                UpdatedAt=None, CreatedAt="x", FRUNS=None)
    base.update(kw)
    return SimpleNamespace(**base)


# ═════════════════════════════════════════════════════════════════════════════
# Franchisee field rules (_apply_franchisee_fields)
# ═════════════════════════════════════════════════════════════════════════════

def test_AP_011_phone1_never_overwritten_new_phone_goes_to_phone2():
    fr = _fr(Phone1="703-555-0100")
    writers._apply_franchisee_fields(fr, {"HQPhone1": "703-555-0199"})
    assert fr.Phone1 == "703-555-0100"
    assert fr.Phone2 == "703-555-0199"


def test_AP_011_empty_phone1_is_written_directly():
    fr = _fr(Phone1=None)
    writers._apply_franchisee_fields(fr, {"FranchiseePhone1": "703-555-0199"})
    assert fr.Phone1 == "703-555-0199"
    assert fr.Phone2 is None


def test_AP_011_same_phone_is_noop():
    fr = _fr(Phone1="703-555-0100", Phone2="703-555-0111")
    writers._apply_franchisee_fields(fr, {"HQPhone1": "703-555-0100"})
    assert (fr.Phone1, fr.Phone2) == ("703-555-0100", "703-555-0111")
    assert fr.UpdatedAt is None


def test_AP_012_incoming_equals_phone2_promotes_and_clears_phone2():
    fr = _fr(Phone1="703-555-0100", Phone2="703-555-0199")
    writers._apply_franchisee_fields(fr, {"HQPhone1": "703-555-0199"})
    assert fr.Phone1 == "703-555-0199"
    assert fr.Phone2 is None


def test_AP_013_existing_email_kept():
    fr = _fr(Email="a@x.com")
    writers._apply_franchisee_fields(fr, {"HQEmail": "b@x.com"})
    assert fr.Email == "a@x.com"


def test_AP_013_empty_email_is_written():
    fr = _fr(Email=None)
    writers._apply_franchisee_fields(fr, {"FranchiseeEmail": "b@x.com"})
    assert fr.Email == "b@x.com"


def test_AP_014_website_linkedin_overwritten_when_non_empty():
    fr = _fr(Website="OLD.COM", LinkedIn="WWW.LINKEDIN.COM/IN/OLD")
    writers._apply_franchisee_fields(fr, {"HQWebsite": "NEW.COM",
                                          "FranchiseeLinkedIn": "WWW.LINKEDIN.COM/IN/NEW"})
    assert fr.Website == "NEW.COM"
    assert fr.LinkedIn == "WWW.LINKEDIN.COM/IN/NEW"


def test_AP_014_blank_incoming_keeps_db_values():
    fr = _fr(Website="OLD.COM", LinkedIn="WWW.LINKEDIN.COM/IN/OLD")
    writers._apply_franchisee_fields(fr, {"HQWebsite": "  ", "FranchiseeLinkedIn": None})
    assert fr.Website == "OLD.COM"
    assert fr.LinkedIn == "WWW.LINKEDIN.COM/IN/OLD"


# ═════════════════════════════════════════════════════════════════════════════
# Unit update rules (_update_unit / update_record)
# ═════════════════════════════════════════════════════════════════════════════

def test_AP_015_dedupe_phone_helper():
    assert writers._dedupe_phone("703-555-0199", "703-555-0199") == ("703-555-0199", True)
    assert writers._dedupe_phone("703-555-0199", "703-555-0111") == ("703-555-0199", False)
    assert writers._dedupe_phone("", "703-555-0111") == (None, False)


def test_AP_015_unit_phone1_equal_to_stored_phone2_clears_phone2():
    unit = _unit(Phone1="703-555-0100", Phone2="703-555-0199")
    db = FakeDB({Unit: [unit]})
    writers._update_unit(db, 11, {"UnitPhone": "703-555-0199"}, [A.UPDATE_PHONE_EMAIL])
    assert unit.Phone1 == "703-555-0199"
    assert unit.Phone2 is None


def test_AP_016_rule29_actions_do_not_overwrite_company():
    unit = _unit(UnitCompanyName="ARD INC")
    db = FakeDB({Unit: [unit]})
    rule29 = [A.OVERWRITE_ADDRESS, A.OVERWRITE_CONTACT, A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED]
    writers._update_unit(db, 11, {"UnitCompanyName": "BETTER PLACE LLC"}, rule29)
    assert unit.UnitCompanyName == "ARD INC"


def test_AP_016_control_overwrite_company_token_does_overwrite():
    unit = _unit(UnitCompanyName="ARD INC")
    db = FakeDB({Unit: [unit]})
    writers._update_unit(db, 11, {"UnitCompanyName": "BETTER PLACE LLC"}, [A.OVERWRITE_COMPANY])
    assert unit.UnitCompanyName == "BETTER PLACE LLC"


@pytest.mark.xfail(
    strict=True,
    reason="DEFECT: parse_actions() merges canonical_actions(outcome) into the rule's actions; "
           "EUEF canonical actions include 'overwrite company name', so a Rule 29 record "
           "applied through update_record still overwrites UnitCompanyName.",
)
def test_AP_016_rule29_record_through_update_record_keeps_company():
    from app.models.project import FileType
    unit = _unit(UnitCompanyName="ARD INC")
    db = FakeDB({Unit: [unit]})
    record = SimpleNamespace(
        outcome_str="existing_unit_existing_franchisee",
        MatchDetail={"actions": [A.OVERWRITE_ADDRESS, A.OVERWRITE_CONTACT,
                                 A.UPDATE_PHONE_EMAIL, A.UPDATE_LAST_UPDATED]},
        EditedData=None,
    )
    writers.update_record(db, 11, {"UnitCompanyName": "BETTER PLACE LLC"},
                          FileType.unit_address, record=record)
    assert unit.UnitCompanyName == "ARD INC"


def test_AP_017_blank_unit_store_id_clears_U_prefixed_number():
    unit = _unit(UnitNumber="U123")
    db = FakeDB({Unit: [unit]})
    writers._update_unit(db, 11, {"UnitStoreId": ""}, [])
    assert unit.UnitNumber is None


def test_AP_017_blank_unit_store_id_keeps_non_U_number():
    """Code only clears system-generated 'U…' numbers; others are kept (workbook only covers U123)."""
    unit = _unit(UnitNumber="A123")
    db = FakeDB({Unit: [unit]})
    writers._update_unit(db, 11, {"UnitStoreId": ""}, [])
    assert unit.UnitNumber == "A123"


def test_AP_018_franchisee_company_matching_other_franchisee_transfers_unit():
    unit = _unit()
    fu = SimpleNamespace(FranchiseeID=1, UnitID=11)
    current = _fr(Id=1, Name="ACME LLC")
    other = _fr(Id=2, Name="BETA LLC")
    db = FakeDB({Unit: [unit], FranchiseeUnit: [fu], Franchisee: [current, other]})
    with patch.object(writers, "update_franchisee_unit_count") as cnt:
        fid = writers._update_unit(db, 11, {"FranchiseeCompany": "beta llc"}, [A.OVERWRITE_ADDRESS])
    assert fu.FranchiseeID == 2
    assert current.Name == "ACME LLC"   # not renamed
    assert other.Name == "BETA LLC"     # target not renamed either
    assert fid == 2
    cnt.assert_any_call(db, 1)
    cnt.assert_any_call(db, 2)
    name_q = [s for s in db.executed if FakeDB._entity(s) is Franchisee][1]
    sql = _sql(name_q)
    assert "StatusID] = 1" in sql and "!= 1" in sql


def test_AP_018_control_no_other_franchisee_renames_current():
    unit = _unit()
    fu = SimpleNamespace(FranchiseeID=1, UnitID=11)
    current = _fr(Id=1, Name="ACME LLC")
    db = FakeDB({Unit: [unit], FranchiseeUnit: [fu], Franchisee: [current, []]})
    writers._update_unit(db, 11, {"FranchiseeCompany": "NEWCO LLC"}, [A.OVERWRITE_ADDRESS])
    assert fu.FranchiseeID == 1
    assert current.Name == "NEWCO LLC"


@pytest.mark.xfail(
    strict=True,
    reason="DEFECT: _update_unit returns franchisee_id under KEEP_CONTACT before the variable "
           "is assigned -> UnboundLocalError.",
)
def test_AP_019_keep_contact_action_updates_unit_without_error():
    unit = _unit()
    fu = SimpleNamespace(FranchiseeID=7, UnitID=11)
    db = FakeDB({Unit: [unit], FranchiseeUnit: [fu], Franchisee: [_fr(Id=7)]})
    result = writers._update_unit(
        db, 11, {"UnitPhone": "703-555-0199"},
        [A.OVERWRITE_ADDRESS, A.KEEP_CONTACT, A.UPDATE_PHONE_EMAIL],
    )
    assert result == 7
    assert unit.Phone1 == "703-555-0199"


def test_AP_020_same_name_other_franchisee_not_reused():
    db = FakeDB({Contact: [[]]})  # franchisee-scoped lookup finds nothing
    contact = writers._find_or_create_contact(db, "Rob Hanson", {}, franchisee_id=42)
    assert isinstance(contact, Contact)
    assert contact.Name == "Rob Hanson"
    assert db.added_of(Contact) == [contact]
    sql = _sql(db.executed[0])
    assert "FranchiseeContact" in sql and "FranchiseeID] = 42" in sql


def test_AP_020_same_name_same_franchisee_reused():
    existing = SimpleNamespace(Id=5, Name="ROB HANSON", Phone1=None, Phone2=None, Ext1=None,
                               Email=None, Email2=None, Title=None, LinkedIn=None,
                               Facebook=None, HomeAddressID=None, UpdatedAt=None)
    db = FakeDB({Contact: [existing]})
    contact = writers._find_or_create_contact(db, "rob hanson", {}, franchisee_id=42)
    assert contact is existing
    assert db.added_of(Contact) == []


def test_AP_020_no_franchisee_always_creates_new_contact():
    db = FakeDB()
    contact = writers._find_or_create_contact(db, "Rob Hanson", {}, franchisee_id=None)
    assert db.executed == []
    assert db.added_of(Contact) == [contact]


# ═════════════════════════════════════════════════════════════════════════════
# HQ office rules
# ═════════════════════════════════════════════════════════════════════════════

_HQ_ADDR = SimpleNamespace(Id=100, Address1="4300 WILSON BLVD", Address2=None,
                           City="ARLINGTON", State="VA", Zip="22203")


def test_AP_021_same_hq_address_is_not_different():
    assert writers._is_different_hq_address(
        _HQ_ADDR, "4300 Wilson Boulevard", None, "Arlington", "VA", "22203") is False


def test_AP_022_different_zip_is_different():
    assert writers._is_different_hq_address(
        _HQ_ADDR, "4300 Wilson Blvd", None, "Arlington", "VA", "22209") is True


def test_AP_022_different_street_is_different():
    assert writers._is_different_hq_address(
        _HQ_ADDR, "900 Pine Rd", None, "Arlington", "VA", "22203") is True


def test_AP_022_address_threshold_is_95():
    """Boundary: the address comparison uses FieldMatcher(threshold=95); a 94 is a non-match."""
    captured = {}

    class _FM:
        def __init__(self, *a, threshold=None, **k):
            captured["threshold"] = threshold

        def match(self, a, b):
            return (False, 94.0, None)

    with patch("app.matching.matchers.FieldMatcher", _FM):
        assert writers._is_different_hq_address(
            _HQ_ADDR, "4300 Wilson Blvd", None, "Arlington", "VA", "22203") is True
    assert captured["threshold"] == 95


def test_AP_021_upsert_hq_office_updates_matching_office():
    office = SimpleNamespace(Id=55, AddressID=100, IsHQ=False)
    addr = SimpleNamespace(**vars(_HQ_ADDR), UpdatedAt=None)
    db = FakeDB({FranchiseeOffice: [[office]], Address: [addr, addr]})
    data = {"HQAddress1": "4300 Wilson Blvd", "HQCity": "ARLINGTON", "HQState": "VA",
            "HQZip": "22203"}
    oid = writers._upsert_hq_office(db, 1, data, existing_franchisee_id=1)
    assert oid == 55
    assert office.IsHQ is True
    assert addr.Address1 == "4300 Wilson Blvd"
    assert db.added == []


def test_AP_022_upsert_hq_office_inserts_new_office_when_different():
    office = SimpleNamespace(Id=55, AddressID=100, IsHQ=True)
    db = FakeDB({FranchiseeOffice: [[office]], Address: [_HQ_ADDR]})
    data = {"HQAddress1": "4300 Wilson Blvd", "HQCity": "ARLINGTON", "HQState": "VA",
            "HQZip": "22209"}
    oid = writers._upsert_hq_office(db, 1, data, existing_franchisee_id=1)
    new_offices = db.added_of(FranchiseeOffice)
    assert len(db.added_of(Address)) == 1
    assert len(new_offices) == 1 and new_offices[0].IsHQ is True
    assert oid == new_offices[0].Id


def _office_db(fr):
    office = SimpleNamespace(Id=55, FranchiseeID=9, AddressID=None, IsHQ=False)
    return office, FakeDB({FranchiseeOffice: [office], Franchisee: [fr]})


def test_AP_023_mark_office_as_hq_makes_target_sole_hq():
    office, db = _office_db(_fr(Id=9))
    res = writers.mark_office_as_hq(db, 55, {})
    assert office.IsHQ is True
    assert res == {"OfficeId": 55, "FranchiseeId": 9}
    updates = [s for s in db.executed if s.is_dml]
    assert len(updates) == 1
    sql = _sql(updates[0])
    assert sql.startswith("UPDATE [FranchiseeOffice]")
    assert "IsHQ" in sql and "FranchiseeID] = 9" in sql


@pytest.mark.xfail(strict=True,
                   reason="DEFECT: mark_office_as_hq overwrites Franchisee.Email unconditionally.")
def test_AP_024_mark_office_as_hq_keeps_existing_email():
    fr = _fr(Id=9, Email="a@x.com")
    _, db = _office_db(fr)
    writers.mark_office_as_hq(db, 55, {"hqemail": "b@x.com"})
    assert fr.Email == "a@x.com"


def test_AP_025_create_hq_office_returns_office_id():
    db = FakeDB({FranchiseeOffice: [SimpleNamespace(Id=200)]})
    res = writers.create_hq_office(db, 9, {"hq_address1": "1 Elm St"})
    assert res == {"OfficeId": 200, "FranchiseeId": 9}


@pytest.mark.xfail(
    strict=True,
    reason="DEFECT: insert_record(hq_address) returns {'OfficeId': hq_addr.Id} - the Address id, "
           "not the FranchiseeOffice id.",
)
def test_AP_025_insert_record_hq_returns_office_id_not_address_id():
    from app.models.project import FileType
    db = FakeDB({Franchisee: [_fr(Id=9)]})
    res = writers.insert_record(db, {"HQAddress1": "1 Elm St", "HQZip": "22203"},
                                FileType.hq_address, existing_franchisee_id=9)
    office = db.added_of(FranchiseeOffice)[0]
    assert res["OfficeId"] == office.Id   # 200, actual returns Address id 100


# ═════════════════════════════════════════════════════════════════════════════
# Franchisee resolution (batch._resolve_franchisee_id) and HQ-group sharing
# ═════════════════════════════════════════════════════════════════════════════

def test_AP_008_existing_franchisee_reused_by_exact_name_cross_brand():
    db = FakeDB({Franchisee: [_fr(Id=77, Name="ABC INC")]})
    fid = batch_mod._resolve_franchisee_id(db, {"FranchiseeCompany": "abc inc", "Fruns": 123})
    assert fid == 77
    assert db.added == []
    sql = _sql(db.executed[0])
    assert "lower(trim(" in sql.lower() and "'abc inc'" in sql
    assert "StatusID] = 1" in sql
    assert "JOIN" not in sql.upper() and "FranchiseeBrand" not in sql  # no brand scoping


def test_AP_009_new_franchisee_named_from_contacts():
    db = FakeDB({Franchisee: [[]]})
    fid = batch_mod._resolve_franchisee_id(db, {
        "FranchiseeCompany": "", "UnitCompanyName": "",
        "Contacts": [{"ContactName": "A"}, {"ContactName": "B"}],
    })
    created = db.added_of(Franchisee)
    assert len(created) == 1
    assert created[0].Name == "A / B"
    assert fid == created[0].Id


def test_AP_009_fallback_prefers_unit_company_over_contacts():
    db = FakeDB({Franchisee: [[]]})
    batch_mod._resolve_franchisee_id(db, {"UnitCompanyName": "XYZ LLC",
                                          "Contacts": [{"ContactName": "A"}]})
    assert db.added_of(Franchisee)[0].Name == "XYZ LLC"


def test_AP_009_no_name_at_all_raises():
    with pytest.raises(ValueError, match="Franchisee name is missing"):
        batch_mod._resolve_franchisee_id(FakeDB(), {"Contacts": []})


def test_AP_010_hq_group_member_shares_new_franchisee_with_siblings():
    sib1 = SimpleNamespace(MatchedFranchiseeId=None)
    sib2 = SimpleNamespace(MatchedFranchiseeId=None)
    db = FakeDB({Record: [[sib1, sib2]]})
    rec = SimpleNamespace(Id=10, ProjectId=1, MatchedFranchiseeId=None,
                          MatchDetail={"hq_group": {"key": "7035550100"}})
    batch_mod._share_franchisee_with_hq_group(db, rec, 900)
    assert sib1.MatchedFranchiseeId == 900 and sib2.MatchedFranchiseeId == 900
    sql = _sql(db.executed[0])
    assert "$.hq_group.key" in sql and "'7035550100'" in sql


def test_AP_010_noop_without_group_or_with_explicit_franchisee():
    db = FakeDB()
    batch_mod._share_franchisee_with_hq_group(
        db, SimpleNamespace(Id=1, ProjectId=1, MatchedFranchiseeId=None, MatchDetail={}), 900)
    batch_mod._share_franchisee_with_hq_group(
        db, SimpleNamespace(Id=1, ProjectId=1, MatchedFranchiseeId=5,
                            MatchDetail={"hq_group": {"key": "k"}}), 900)
    assert db.executed == []


# ═════════════════════════════════════════════════════════════════════════════
# Batch selection / stale guard / failure / success (apply_batch_to_db)
# ═════════════════════════════════════════════════════════════════════════════

def _rec(status: ReviewStatus, rid: int = 1, **kw) -> MagicMock:
    from app.db.id_maps import REVIEW_STATUS_IDS
    r = MagicMock()
    r.Id = rid
    r.ReviewStatus = status
    r.ReviewStatusId = REVIEW_STATUS_IDS[status.value]
    r.Outcome = "existing_unit_existing_franchisee"
    r.IncomingData = {"Address1": "100 MAIN ST"}
    r.EditedData = {}
    r.ExistingData = None
    r.MatchDetail = {"matched_unit_id": 11}
    r.MatchedFranchiseeId = 1
    for k, v in kw.items():
        setattr(r, k, v)
    return r


def _run_batch(records, *, apply_one=None, check=None, **filters):
    fake_db = MagicMock()
    scalars = MagicMock()
    scalars.all.side_effect = [[r.Id for r in records], list(records)]
    fake_db.execute.return_value.scalars.return_value = scalars
    project = MagicMock()
    project.Id = 1
    user = MagicMock()
    user.Id = "user-001"
    apply_one = apply_one or MagicMock(return_value=("updated", {"UnitId": 11}))
    with (
        patch("app.db.crud_project.get_project", return_value=project),
        patch("app.db.crud_project.get_pending_count", return_value=0),
        patch("app.db.crud_project.update_project_status"),
        patch("app.db.crud_project.recalculate_project_status"),
        patch.object(batch_mod, "_apply_one", apply_one),
        patch.object(batch_mod, "log_change"),
        patch.object(batch_mod, "build_changes", return_value=[]),
        patch.object(batch_mod, "mark_record_applied") as mark,
        patch.object(batch_mod, "delete_marked_candidates"),
        patch.object(batch_mod, "delete_unselected_candidates"),
        patch.object(batch_mod, "_schedule_brand_deletes"),
        patch.object(batch_mod, "check_existing_data_changed",
                     check or MagicMock(return_value=None)),
    ):
        summary = batch_mod.apply_batch_to_db(fake_db, "proj-001", user, **filters)
    return summary, fake_db, apply_one, mark


def test_AP_001_selection_query_only_approved():
    _, db, _, _ = _run_batch([])
    q = db.execute.call_args_list[0][0][0]
    sql = _sql(q)
    assert "ReviewStatusId] = 2" in sql   # approved


def test_AP_001_only_approved_record_is_written():
    approved = _rec(ReviewStatus.approved, 1)
    pending = _rec(ReviewStatus.pending, 2)
    rejected = _rec(ReviewStatus.rejected, 3)
    summary, _, apply_one, mark = _run_batch([approved, pending, rejected])
    assert apply_one.call_count == 1
    assert apply_one.call_args[0][1] is approved
    mark.assert_called_once()
    assert summary["rejected"] == 1


def test_AP_002_filters_narrow_selection():
    _, db, _, _ = _run_batch(
        [],
        record_ids=[123, 456],
        outcomes=["existing_unit_transfer_franchisee", "new_unit_existing_franchisee"],
        match_types=["exact_match", "fuzzy_match"],
        brands=["Pizza Palace|123", "Burger Barn|null"],
        score_filters=["addr:gte:90"],
    )
    sql = _sql(db.execute.call_args_list[0][0][0])
    assert "123, 456" in sql
    # transfer = EUNF (2) with MatchedFranchiseeId set; NUEF = 3
    assert "OutcomeId] = 2" in sql and "MatchedFranchiseeId] IS NOT NULL" in sql
    assert "OutcomeId] = 3" in sql
    assert "MatchTypeId] IN (1, 3)" in sql
    assert "'Pizza Palace'" in sql and "Fruns] = 123" in sql and "'Burger Barn'" in sql
    assert "$.scores.addr" in sql and ">= 90" in sql


def test_AP_002_new_franchisee_outcome_requires_null_matched_fid():
    _, db, _, _ = _run_batch([], outcomes=["existing_unit_new_franchisee"])
    sql = _sql(db.execute.call_args_list[0][0][0])
    assert "OutcomeId] = 2" in sql and "MatchedFranchiseeId] IS NULL" in sql


def test_AP_002_invalid_score_filter_raises():
    with pytest.raises(ValueError, match="Unknown score signal"):
        _run_batch([], score_filters=["phone:gte:1"])


def _stale_record(snapshot: dict):
    return SimpleNamespace(
        ExistingData=[{"UnitId": 11, **snapshot}], MatchDetail={"matched_unit_id": 11},
        MatchedFranchiseeId=None, Outcome="existing_unit_existing_franchisee", outcome_str=None,
    )


def _live_db(unit, addr):
    db = MagicMock()
    db.get.side_effect = lambda model, ident: unit if model is Unit else addr
    return db


_LIVE_ADDR = SimpleNamespace(Address1="100 MAIN ST", Address2=None, City="SPRINGFIELD",
                             State="IL", Zip="62701")


def _live_unit(**kw):
    base = dict(UnitNumber=None, FRUNS=None, UnitCompanyName="ABC INC", Phone1="703-555-0100",
                Ext1=None, Phone2=None, Email=None, POS=None, AddressID=1)
    base.update(kw)
    return SimpleNamespace(**base)


def test_AP_003_live_change_detected():
    rec = _stale_record({"UnitPhone": "703-555-0100", "Address1": "100 MAIN ST"})
    msg = batch_mod.check_existing_data_changed(
        _live_db(_live_unit(Phone1="703-555-0999"), _LIVE_ADDR), rec)
    assert msg.startswith("Live database data has changed")
    assert "UnitPhone" in msg


def test_AP_003_stale_record_auto_rejected_and_not_written():
    rec = _rec(ReviewStatus.approved)
    summary, _, apply_one, _ = _run_batch(
        [rec], check=MagicMock(return_value="Live database data has changed: UnitPhone"))
    apply_one.assert_not_called()
    assert rec.ReviewStatus == ReviewStatus.rejected
    assert rec.ReviewStatusId == 3
    assert rec.RejectionReason.startswith("Live database data has changed")
    assert summary["errors"] == 1


def test_AP_004_case_and_whitespace_only_not_stale():
    rec = _stale_record({"UnitCompanyName": "abc inc ", "Address1": " 100 main st"})
    assert batch_mod.check_existing_data_changed(
        _live_db(_live_unit(UnitCompanyName="ABC INC"), _LIVE_ADDR), rec) is None


def test_AP_005_writer_error_rolls_back_and_rejects():
    rec = _rec(ReviewStatus.approved)
    summary, db, _, mark = _run_batch(
        [rec], apply_one=MagicMock(side_effect=RuntimeError("boom")))
    db.begin_nested.return_value.rollback.assert_called()
    assert rec.ReviewStatusId == 3
    assert rec.RejectionReason == "Apply failed: boom"
    assert summary["errors"] == 1
    mark.assert_not_called()


def test_AP_006_success_marks_record_applied():
    rec = _rec(ReviewStatus.approved, rid=42)
    summary, db, _, mark = _run_batch([rec])
    mark.assert_called_once_with(db, 42, "user-001")
    assert summary["errors"] == 0


def test_AP_006_mark_record_applied_sets_status_applied():
    from app.services.apply.audit import mark_record_applied
    db = MagicMock()
    mark_record_applied(db, 42, "user-001")
    stmt = db.execute.call_args[0][0]
    compiled = stmt.compile(dialect=mssql.dialect())
    assert str(compiled).startswith("UPDATE")
    assert compiled.params["ReviewStatusId"] == 5   # applied
    assert compiled.params["UpdatedBy"] == "user-001"
    assert 42 in compiled.params.values()


@pytest.mark.parametrize("outcome", ["existing_unit_existing_franchisee",
                                     "existing_unit_new_franchisee"])
def test_AP_007_existing_outcome_without_unit_id_is_error(outcome):
    rec = SimpleNamespace(Id=1, ReviewStatus=ReviewStatus.approved, ReviewStatusId=2,
                          Outcome=outcome, outcome_str=outcome, project=None,
                          MatchDetail={}, MatchedUnitId=None, MatchedFranchiseeId=5)
    summary = {"inserted": 0, "updated": 0, "rejected": 0, "errors": 0}
    with patch.object(batch_mod, "update_record") as upd:
        action, res = batch_mod._apply_one(MagicMock(), rec, {}, None, summary)
    assert (action, res) == ("error", {})
    assert summary["errors"] == 1
    upd.assert_not_called()


# ═════════════════════════════════════════════════════════════════════════════
# Project completion (crud_project.recalculate_project_status)
# ═════════════════════════════════════════════════════════════════════════════

@pytest.mark.parametrize("remaining,expected", [(0, "completed"), (3, "review")])
def test_AP_026_project_completed_when_nothing_left_to_apply(remaining, expected):
    from app.db import crud_project
    ProjectStatus = crud_project.ProjectStatus
    project = SimpleNamespace(Id=1, Status=ProjectStatus.applying)
    db = MagicMock()
    db.execute.return_value.scalar_one.return_value = remaining
    with (
        patch.object(crud_project, "get_project", return_value=project),
        patch.object(crud_project, "update_project_status") as ups,
    ):
        status = crud_project.recalculate_project_status(db, 1)
    assert status.value == expected
    ups.assert_called_once_with(db, 1, ProjectStatus(expected))
