"""
Build upload workbooks from staging franchisee data so each fireable
matching rule has at least six incoming rows.

Credentials come from the environment:
  DB_USER, DB_PASSWORD, FIT_EMAIL, FIT_PASSWORD
Optional:
  FIT_BASE_URL  (default https://zeeimport-dev.frandata.com)
  FIT_UPLOAD=1  to analyze + start matching (does not approve or apply)
"""
from __future__ import annotations

import json
import os
import sys
import uuid
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime

import pyodbc
from openpyxl import Workbook

FRUNS = (11600, 13207, 11425, 18065, 11497, 11428)
BASE_URL = os.environ.get("FIT_BASE_URL", "https://zeeimport-dev.frandata.com").rstrip("/")
OUT_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "generated")
RUN_COUNTER = os.path.join(OUT_DIR, ".testrun_count")
RESET_EVERY = 5

HEADERS = [
    "FRUNS", "BRANDNAME", "PROGRAM", "UNIT/STORE #", "UNIT COMPANY NAME", "CONTACT NAME",
    "ADDRESS1", "ADDRESS2", "CITY", "STATE", "ZIP",
    "Unit PHONE", "Unit PHONE Ext", "Unit PHONE2", "UNIT EMAIL",
    "UNIT-STARTEDATE", "UNIT-AGREEMENTDATE",
    "Contact PHONE1", "Contact PHONE Ext", "Contact PHONE2", "CONTACT EMAIL1", "CONTACT EMAIL2",
    "SOURCEID", "SOURCE DATE",
    "HQ ADDRESS1", "HQ ADDRESS2", "HQCITY", "HQSTATE", "HQZIP",
    "HQPHONE1", "HQPHONE Ext", "HQPHONE2", "HQEMAIL", "HQWEBSITE", "VERIFIEDUNIT",
    "FRANCHISEE COMPANY", "UNIT ID", "FRANCHISEE ID", "CONTACT ID", "COMPANY NAME",
    "CONTACT LINKEDIN",
    "ExpectedRule", "AddressStyle", "BlankFields", "MatchType", "Source",
]

# One blank, then each pair. "none blank" is the all-four-filled case.
FIELD_PATTERNS = [
    ("none blank", frozenset()),
    ("HQ phone blank", frozenset({"hq"})),
    ("contact blank", frozenset({"contact"})),
    ("company blank", frozenset({"company"})),
    ("address blank", frozenset({"address"})),
    ("HQ phone + contact blank", frozenset({"hq", "contact"})),
    ("HQ phone + company blank", frozenset({"hq", "company"})),
    ("HQ phone + address blank", frozenset({"hq", "address"})),
    ("contact + company blank", frozenset({"contact", "company"})),
    ("contact + address blank", frozenset({"contact", "address"})),
    ("company + address blank", frozenset({"company", "address"})),
]

# Applied to every field that the blank-pattern left filled.
# exact: the live value, unchanged.
# normalized: raw text differs, normalisation makes it equal (score 100).
# fuzzy: still a match, score at or above the field threshold and below 100.
# ai: similar but under the fuzzy threshold, inside the 75–threshold band the AI gate uses.
MATCH_TYPES = ("exact", "normalized", "fuzzy", "ai")
ADDR_FUZZY = 92
COMPANY_FUZZY = 88
CONTACT_FUZZY = 85
AI_LOW = 75

RULES_FILE = os.path.join(os.path.dirname(__file__), "rules_to_test.txt")
ENABLED_RULES: set[str] | None = None

ABBREV = [
    (" STREET", " ST"), (" ST", " STREET"),
    (" AVENUE", " AVE"), (" AVE", " AVENUE"),
    (" BOULEVARD", " BLVD"), (" BLVD", " BOULEVARD"),
    (" DRIVE", " DR"), (" DR", " DRIVE"),
    (" ROAD", " RD"), (" RD", " ROAD"),
    (" LANE", " LN"), (" LN", " LANE"),
    (" COURT", " CT"), (" CT", " COURT"),
    (" TERRACE", " TER"), (" TER", " TERRACE"),
    (" PARKWAY", " PKWY"), (" PKWY", " PARKWAY"),
    (" HIGHWAY", " HWY"), (" HWY", " HIGHWAY"),
]


def norm(value) -> str:
    return " ".join(str(value or "").upper().split())


def fuzz_text(value: str) -> str:
    text = str(value or "").strip()
    if len(text) < 4:
        return text + "X"
    chars = list(text)
    for i, ch in enumerate(chars):
        if ch.isalpha() and i > 2:
            chars.insert(i, ch)
            return "".join(chars)
    return text + "X"


def swap_abbrev(value: str) -> str | None:
    upper = str(value or "").upper()
    for src, dst in ABBREV:
        if src in f" {upper} ":
            return upper.replace(src, dst, 1).strip()
    return None


def styled_address(addr: str, style: str, salt: int) -> str:
    base = str(addr or "").strip()
    if style == "abbrev":
        return swap_abbrev(base) or fuzz_text(base)
    if style == "fuzzy":
        return fuzz_text(base)
    if style == "fake":
        return f"{9000 + salt} QA SAMPLE LN"
    return base


def fake_company(salt: int) -> str:
    return f"QA SAMPLE HOLDINGS {salt:03d} LLC"


def fake_person(salt: int) -> str:
    return f"QA SAMPLE PERSON {salt:03d}"


def connect():
    user = os.environ["DB_USER"]
    password = os.environ["DB_PASSWORD"]
    cs = (
        "Driver={ODBC Driver 18 for SQL Server};"
        "Server=tcp:fdazsqlstg.database.windows.net,1433;"
        "Database=FranchiseeDB-DEV;"
        f"Uid={user};Pwd={password};"
        "Authentication=ActiveDirectoryPassword;"
        "Encrypt=yes;TrustServerCertificate=no;"
    )
    return pyodbc.connect(cs, timeout=60)


def load_units(conn) -> list[dict]:
    ids = ",".join(str(n) for n in FRUNS)
    sql = f"""
    SELECT
        u.Id AS UnitId,
        u.FRUNS,
        b.BrandName,
        u.Program,
        u.UnitNumber,
        u.UnitCompanyName,
        u.Phone1 AS UnitPhone,
        u.Ext1 AS UnitPhoneExt,
        u.Phone2 AS UnitPhone2,
        u.Email AS UnitEmail,
        a.Address1, a.Address2, a.City, a.State, a.Zip,
        f.Id AS FranchiseeId,
        f.Name AS FranchiseeName,
        f.Phone1 AS HQPhone1,
        f.Phone2 AS HQPhone2,
        f.Email AS HQEmail,
        f.Website AS HQWebsite,
        hq.Address1 AS HQAddress1,
        hq.Address2 AS HQAddress2,
        hq.City AS HQCity,
        hq.State AS HQState,
        hq.Zip AS HQZip,
        ct.ContactId,
        ct.ContactName,
        ct.ContactPhone1,
        ct.ContactPhoneExt,
        ct.ContactPhone2,
        ct.ContactEmail1,
        ct.ContactEmail2,
        ct.ContactCount,
        ct.ContactNames
    FROM Unit u
    JOIN Brand b ON b.FRUNS = u.FRUNS
    JOIN FranchiseeUnit fu ON fu.UnitID = u.Id
    JOIN Franchisee f ON f.Id = fu.FranchiseeID AND f.StatusID = 1
    LEFT JOIN Address a ON a.Id = u.AddressID
    OUTER APPLY (
        SELECT TOP 1 oa.Address1, oa.Address2, oa.City, oa.State, oa.Zip
        FROM FranchiseeOffice fo
        JOIN Address oa ON oa.Id = fo.AddressID
        WHERE fo.FranchiseeID = f.Id AND fo.IsHQ = 1
    ) hq
    OUTER APPLY (
        SELECT
            MIN(c.Id) AS ContactId,
            MIN(c.Name) AS ContactName,
            MIN(c.Phone1) AS ContactPhone1,
            MIN(c.Ext1) AS ContactPhoneExt,
            MIN(c.Phone2) AS ContactPhone2,
            MIN(c.Email) AS ContactEmail1,
            MIN(c.Email2) AS ContactEmail2,
            COUNT(c.Id) AS ContactCount,
            STRING_AGG(CAST(c.Name AS nvarchar(200)), ' | ') AS ContactNames
        FROM FranchiseeContact fc
        JOIN Contact c ON c.Id = fc.ContactID
        WHERE fc.FranchiseeID = f.Id AND c.Name IS NOT NULL AND LTRIM(RTRIM(c.Name)) <> ''
    ) ct
    WHERE u.FRUNS IN ({ids})
      AND a.Address1 IS NOT NULL AND LTRIM(RTRIM(a.Address1)) <> ''
    """
    cur = conn.cursor()
    cur.execute(sql)
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, rec)) for rec in cur.fetchall()]
    print(f"loaded {len(rows)} unit rows")
    return rows


def has_addr(u) -> bool:
    return bool(norm(u.get("Address1")) and norm(u.get("City")) and norm(u.get("State")) and norm(u.get("Zip")))


def contact_names(u) -> list[str]:
    raw = u.get("ContactNames") or u.get("ContactName") or ""
    parts = [p.strip() for p in str(raw).split("|")]
    return [p for p in parts if p and norm(p) not in {"NA", "N/A", "NONE", "NULL"}]


def same(a, b) -> bool:
    return bool(norm(a)) and norm(a) == norm(b)


def addr_key(u) -> tuple:
    return (u["FRUNS"], norm(u["Address1"]), norm(u["City"]), norm(u["State"]), norm(u["Zip"])[:5])


def blank_row() -> dict:
    return {h: "" for h in HEADERS}


def base_row(u, rule: str, style: str, source: str) -> dict:
    row = blank_row()
    row["FRUNS"] = u["FRUNS"]
    row["BRANDNAME"] = u["BrandName"]
    row["PROGRAM"] = u.get("Program") or ""
    row["UNIT/STORE #"] = u.get("UnitNumber") or ""
    row["ADDRESS1"] = u.get("Address1") or ""
    row["ADDRESS2"] = u.get("Address2") or ""
    row["CITY"] = u.get("City") or ""
    row["STATE"] = u.get("State") or ""
    row["ZIP"] = u.get("Zip") or ""
    row["Unit PHONE"] = u.get("UnitPhone") or ""
    row["Unit PHONE Ext"] = u.get("UnitPhoneExt") or ""
    row["Unit PHONE2"] = u.get("UnitPhone2") or ""
    row["UNIT EMAIL"] = u.get("UnitEmail") or ""
    row["Contact PHONE1"] = u.get("ContactPhone1") or ""
    row["Contact PHONE Ext"] = u.get("ContactPhoneExt") or ""
    row["Contact PHONE2"] = u.get("ContactPhone2") or ""
    row["CONTACT EMAIL1"] = u.get("ContactEmail1") or ""
    row["CONTACT EMAIL2"] = u.get("ContactEmail2") or ""
    row["HQ ADDRESS1"] = u.get("HQAddress1") or ""
    row["HQ ADDRESS2"] = u.get("HQAddress2") or ""
    row["HQCITY"] = u.get("HQCity") or ""
    row["HQSTATE"] = u.get("HQState") or ""
    row["HQZIP"] = u.get("HQZip") or ""
    row["HQPHONE1"] = u.get("HQPhone1") or ""
    row["HQPHONE2"] = u.get("HQPhone2") or ""
    row["HQEMAIL"] = u.get("HQEmail") or ""
    row["HQWEBSITE"] = u.get("HQWebsite") or ""
    row["UNIT ID"] = u.get("UnitId") or ""
    row["FRANCHISEE ID"] = u.get("FranchiseeId") or ""
    row["CONTACT ID"] = u.get("ContactId") or ""
    row["ExpectedRule"] = rule
    row["AddressStyle"] = style
    row["Source"] = source
    return row


def apply_style(row: dict, style: str, salt: int) -> None:
    row["ADDRESS1"] = styled_address(row["ADDRESS1"], style if style != "exact" else "exact", salt)
    row["AddressStyle"] = style
    if style == "fuzzy":
        row["Source"] = row["Source"] + "; address character added so the match is fuzzy rather than exact"


def import_group_key(row: dict) -> tuple:
    """Same key the importer uses to collapse rows before matching."""
    return tuple(norm(row.get(c)) for c in (
        "FRUNS", "UNIT COMPANY NAME", "ADDRESS1", "ADDRESS2", "CITY", "STATE", "ZIP",
    ))


_USED_GROUP_KEYS: set = set()


def load_enabled_rules() -> set[str]:
    """Read rules_to_test.txt. A # starts a comment and that rule is not run."""
    enabled: set[str] = set()
    with open(RULES_FILE, encoding="utf-8") as fh:
        for line in fh:
            text = line.split("#", 1)[0].strip()
            if text:
                enabled.add(text)
    return enabled


def _fill_or_blank(row: dict, unit: dict, blanks: frozenset, salt: int) -> list[str]:
    """Force the four test fields to the requested present/blank pattern.

    A present field keeps the live or rule-built value. If that value is empty,
    a value is created so the pattern is real. A blank field is cleared.
    """
    created: list[str] = []

    if "company" in blanks:
        row["UNIT COMPANY NAME"] = ""
    elif not norm(row.get("UNIT COMPANY NAME")):
        live = norm(unit.get("UnitCompanyName")) or norm(unit.get("FranchiseeName"))
        row["UNIT COMPANY NAME"] = live or fake_company(salt)
        if not live:
            created.append("unit company")

    if "contact" in blanks:
        row["CONTACT NAME"] = ""
    elif not norm(row.get("CONTACT NAME")):
        names = contact_names(unit)
        row["CONTACT NAME"] = names[0] if names else fake_person(salt)
        if not names:
            created.append("contact name")

    if "address" in blanks:
        for col in ("ADDRESS1", "ADDRESS2", "CITY", "STATE", "ZIP"):
            row[col] = ""
    elif not norm(row.get("ADDRESS1")):
        if norm(unit.get("Address1")):
            row["ADDRESS1"] = unit.get("Address1") or ""
            row["ADDRESS2"] = unit.get("Address2") or ""
            row["CITY"] = unit.get("City") or ""
            row["STATE"] = unit.get("State") or ""
            row["ZIP"] = unit.get("Zip") or ""
        else:
            row["ADDRESS1"] = styled_address("", "fake", salt)
            row["CITY"] = unit.get("City") or "AUSTIN"
            row["STATE"] = unit.get("State") or "TX"
            row["ZIP"] = unit.get("Zip") or "73301"
            created.append("address")

    if "hq" in blanks:
        row["HQPHONE1"] = ""
        row["HQPHONE Ext"] = ""
        row["HQPHONE2"] = ""
    elif not norm(row.get("HQPHONE1")):
        row["HQPHONE1"] = f"555-016-{salt % 10000:04d}"
        created.append("HQ phone")

    return created


def _similarity(left: str, right: str) -> int:
    from rapidfuzz.fuzz import token_sort_ratio
    return int(token_sort_ratio(left, right))


def _fuzzy_edit(text: str, threshold: int) -> str:
    """One repeated letter. Stays a fuzzy match and does not normalise back to the original."""
    words = str(text).split()
    if not words:
        return text
    index = max(range(len(words)), key=lambda i: len(words[i]))
    word = words[index]
    if len(word) < 2:
        words[index] = word + "X"
    else:
        words[index] = word[:2] + word[1:]
    candidate = " ".join(words)
    if _similarity(text, candidate) >= threshold:
        return candidate
    words[index] = word + (word[-1] if word else "X")
    return " ".join(words)


def _ai_edit(text: str, threshold: int) -> str:
    """Change letters until the score sits in the AI band: 75 up to the fuzzy threshold."""
    original = str(text)
    chars = list(original)
    alpha = [i for i, ch in enumerate(chars) if ch.isalpha()]
    for count in (1, 2, 3):
        if len(alpha) < count:
            break
        for start in range(len(alpha) - count + 1):
            trial = chars.copy()
            for offset in range(count):
                pos = alpha[start + offset]
                trial[pos] = "Q" if chars[pos].upper() != "Q" else "Z"
            candidate = "".join(trial)
            score = _similarity(original, candidate)
            if AI_LOW <= score < threshold:
                return candidate
    return original


def _normalized_address(address: str) -> str:
    swapped = swap_abbrev(address)
    if swapped and swapped.upper() != address.upper():
        return swapped
    return address


def _normalized_company(name: str) -> str:
    upper = name.upper()
    if "&" in upper:
        return upper.replace("&", " AND ")
    if upper.endswith(" LLC"):
        return upper[:-4] + " L.L.C."
    if upper.endswith(" INC"):
        return upper[:-4] + " INCORPORATED"
    return upper + " LLC"


def _normalized_contact(name: str) -> str:
    parts = name.split()
    if len(parts) >= 2:
        return " ".join(reversed(parts))
    return name


def _normalized_phone(phone: str) -> str:
    digits = "".join(ch for ch in str(phone) if ch.isdigit())
    if len(digits) >= 11 and digits.startswith("1"):
        digits = digits[1:]
    digits = digits[:10]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return phone


def _apply_match_type(row: dict, blanks: frozenset, match_type: str) -> list[str]:
    """Rewrite filled fields so this row exercises one match pass."""
    touched: list[str] = []
    if "address" not in blanks and norm(row.get("ADDRESS1")):
        original = row["ADDRESS1"]
        if match_type == "normalized":
            row["ADDRESS1"] = _normalized_address(original)
        elif match_type == "fuzzy":
            row["ADDRESS1"] = _fuzzy_edit(original, ADDR_FUZZY)
        elif match_type == "ai":
            row["ADDRESS1"] = _ai_edit(original, ADDR_FUZZY)
        touched.append("address")
    if "company" not in blanks and norm(row.get("UNIT COMPANY NAME")):
        original = row["UNIT COMPANY NAME"]
        if match_type == "normalized":
            row["UNIT COMPANY NAME"] = _normalized_company(original)
        elif match_type == "fuzzy":
            row["UNIT COMPANY NAME"] = _fuzzy_edit(original, COMPANY_FUZZY)
        elif match_type == "ai":
            row["UNIT COMPANY NAME"] = _ai_edit(original, COMPANY_FUZZY)
        touched.append("company")
    if "contact" not in blanks and norm(row.get("CONTACT NAME")):
        original = row["CONTACT NAME"]
        if match_type == "normalized":
            row["CONTACT NAME"] = _normalized_contact(original)
        elif match_type == "fuzzy":
            row["CONTACT NAME"] = _fuzzy_edit(original, CONTACT_FUZZY)
        elif match_type == "ai":
            row["CONTACT NAME"] = _ai_edit(original, CONTACT_FUZZY)
        touched.append("contact")
    if "hq" not in blanks and norm(row.get("HQPHONE1")) and match_type == "exact":
        touched.append("HQ phone")
    elif "hq" not in blanks and norm(row.get("HQPHONE1")) and match_type == "normalized":
        row["HQPHONE1"] = _normalized_phone(row["HQPHONE1"])
        touched.append("HQ phone")
    row["MatchType"] = match_type
    return touched


def expand(rule: str, bases: list[dict], make, source: str) -> list[dict]:
    if ENABLED_RULES is not None and rule not in ENABLED_RULES:
        print(f"  {rule}: skipped")
        return []
    if not bases:
        print(f"  {rule}: no live base rows")
        return []
    rows = []
    i = 0
    for label, blanks in FIELD_PATTERNS:
        for match_type in MATCH_TYPES:
            placed = False
            tries = 0
            while not placed and tries < max(20, len(bases)):
                unit = bases[i % len(bases)]
                i += 1
                tries += 1
                row = make(unit, "exact", i)
                row["ExpectedRule"] = rule
                created = _fill_or_blank(row, unit, blanks, i)
                touched = _apply_match_type(row, blanks, match_type)
                row["BlankFields"] = label
                note = f"pattern: {label}; match: {match_type}"
                if touched:
                    note += " on " + ", ".join(touched)
                if created:
                    note += "; created because the live value was blank: " + ", ".join(created)
                row["Source"] = f"{row.get('Source') or source}; {note}"
                gkey = import_group_key(row)
                if gkey in _USED_GROUP_KEYS:
                    continue
                _USED_GROUP_KEYS.add(gkey)
                rows.append(row)
                placed = True
            if not placed:
                print(f"  {rule}: could not place a unique row for '{label}' / {match_type}")
    print(f"  {rule}: {len(rows)} rows from {len(bases)} live bases ({source})")
    return rows


def build_unit_rows(units: list[dict]) -> list[dict]:
    usable = [u for u in units if has_addr(u) and u.get("FranchiseeId") and norm(u.get("FranchiseeName"))]
    by_brand: dict[int, list[dict]] = defaultdict(list)
    for u in usable:
        by_brand[u["FRUNS"]].append(u)

    def names_for(brand, name) -> set[int]:
        return {x["FranchiseeId"] for x in by_brand[brand] if same(x["FranchiseeName"], name)}

    def unique_franchisee(u) -> bool:
        return len(names_for(u["FRUNS"], u["FranchiseeName"])) == 1

    addr_groups: dict[tuple, list[dict]] = defaultdict(list)
    for u in usable:
        addr_groups[addr_key(u)].append(u)
    dup_groups = [g for g in addr_groups.values() if len({x["UnitId"] for x in g}) > 1]

    with_contact = [u for u in usable if contact_names(u)]
    no_contact = [u for u in usable if not contact_names(u)]
    co_eq_fr = [u for u in with_contact if same(u.get("UnitCompanyName"), u["FranchiseeName"]) and unique_franchisee(u)]
    co_ne_fr = [u for u in with_contact if norm(u.get("UnitCompanyName")) and not same(u.get("UnitCompanyName"), u["FranchiseeName"])]
    blank_co = [u for u in usable if not norm(u.get("UnitCompanyName"))]
    blank_co_contact = [u for u in blank_co if contact_names(u)]
    blank_co_nocontact = [u for u in blank_co if not contact_names(u)]
    populated_co = [u for u in usable if norm(u.get("UnitCompanyName"))]
    contact_ne_fr = [u for u in with_contact if not same(contact_names(u)[0], u["FranchiseeName"])]
    both_blank = [u for u in no_contact if same(u.get("UnitCompanyName"), u["FranchiseeName"]) and unique_franchisee(u)]
    unit_co_only = [u for u in no_contact if norm(u.get("UnitCompanyName")) and not same(u.get("UnitCompanyName"), u["FranchiseeName"])]

    rows: list[dict] = []
    _USED_GROUP_KEYS.clear()

    def company_of(u, which="franchisee"):
        if which == "unit":
            return u.get("UnitCompanyName") or ""
        return u["FranchiseeName"]

    def r_all_match(u, style, salt, multi=False):
        row = base_row(u, "", style, "live unit copied")
        row["UNIT COMPANY NAME"] = company_of(u)
        names = contact_names(u)
        if multi:
            extra = names[1] if len(names) > 1 else fake_person(salt)
            joiner = " / " if salt % 2 == 0 else ", "
            row["CONTACT NAME"] = f"{names[0]}{joiner}{extra}"
        else:
            row["CONTACT NAME"] = names[0]
        apply_style(row, style, salt)
        return row

    rows += expand("Rule 30", co_eq_fr or contact_ne_fr, lambda u, s, i: r_all_match(u, s, i, False), "address+company+franchisee+one contact")
    rows += expand("Rule 31", co_eq_fr or contact_ne_fr, lambda u, s, i: r_all_match(u, s, i, True), "same match with two incoming contacts")

    def r_new_contact(u, style, salt):
        row = r_all_match(u, style, salt, False)
        row["CONTACT NAME"] = fake_person(salt)
        row["Source"] = "live unit; incoming contact replaced with a new person"
        return row

    rows += expand("Rule 41", [u for u in (co_eq_fr or contact_ne_fr) if norm(u.get("UnitCompanyName"))], r_new_contact, "new contact person")

    def r_blank_in_contact(u, style, salt):
        row = base_row(u, "", style, "live unit; incoming contact left blank")
        row["UNIT COMPANY NAME"] = company_of(u)
        row["CONTACT NAME"] = ""
        apply_style(row, style, salt)
        return row

    rows += expand("Rule 7", [u for u in (co_eq_fr or with_contact) if contact_names(u) and unique_franchisee(u)], r_blank_in_contact, "DB contact kept, incoming contact blank")

    def r_both_blank(u, style, salt):
        row = r_blank_in_contact(u, style, salt)
        row["Source"] = "live unit with no contact; incoming contact blank"
        return row

    rows += expand("Rule 2", both_blank or no_contact, r_both_blank, "both sides contact-blank")

    def r_unit_co_fr_diff(u, style, salt, with_db_contact: bool):
        row = base_row(u, "", style, "live unit company, different franchisee name")
        row["UNIT COMPANY NAME"] = u.get("UnitCompanyName") or ""
        row["CONTACT NAME"] = ""
        apply_style(row, style, salt)
        return row

    rows += expand("Rule 6", [u for u in co_ne_fr if contact_names(u)], lambda u, s, i: r_unit_co_fr_diff(u, s, i, True), "unit company match, franchisee differs, DB contact")
    rows += expand("Rule 1", unit_co_only or [u for u in co_ne_fr if not contact_names(u)], lambda u, s, i: r_unit_co_fr_diff(u, s, i, False), "unit company match, franchisee differs, contacts blank")

    def r32(u, style, salt):
        row = base_row(u, "", style, "unit company differs from franchisee name")
        row["UNIT COMPANY NAME"] = u.get("UnitCompanyName") or ""
        row["CONTACT NAME"] = contact_names(u)[0]
        apply_style(row, style, salt)
        return row

    rows += expand("Rule 32", [u for u in co_ne_fr if contact_names(u) and not same(contact_names(u)[0], u["FranchiseeName"])], r32, "address+company+contact, franchisee name differs")

    def r34(u, style, salt):
        row = base_row(u, "", style, "DB unit company blank; incoming company is the franchisee")
        row["UNIT COMPANY NAME"] = u["FranchiseeName"]
        row["CONTACT NAME"] = fake_person(salt)
        apply_style(row, style, salt)
        return row

    rows += expand("Rule 34", [u for u in blank_co_contact if unique_franchisee(u)], r34, "blank DB company, new contact")

    def r8(u, style, salt):
        row = r34(u, style, salt)
        row["CONTACT NAME"] = ""
        row["Source"] = "DB unit company blank, DB contact present, incoming contact blank"
        return row

    rows += expand("Rule 8", [u for u in blank_co_contact if unique_franchisee(u)], r8, "blank DB company, incoming contact blank")

    def r3(u, style, salt):
        row = r8(u, style, salt)
        row["CONTACT NAME"] = ""
        row["Source"] = "DB unit company blank and no DB contact"
        return row

    rows += expand("Rule 3", [u for u in blank_co_nocontact if unique_franchisee(u)] or blank_co_nocontact, r3, "blank DB company, both contacts blank")

    def r_transfer(u, style, salt, other):
        row = base_row(u, "", style, f"address from unit {u['UnitId']}; company from franchisee {other['FranchiseeId']}")
        row["UNIT COMPANY NAME"] = other["FranchiseeName"]
        row["CONTACT NAME"] = ""
        apply_style(row, style, salt)
        return row

    def other_franchisee(u, pool):
        for cand in pool:
            if cand["FRUNS"] == u["FRUNS"] and cand["FranchiseeId"] != u["FranchiseeId"] and unique_franchisee(cand):
                return cand
        return None

    transfer_bases = []
    for u in populated_co:
        other = other_franchisee(u, usable)
        if other:
            transfer_bases.append((u, other))
            if len(transfer_bases) >= 12:
                break
    rows += expand(
        "Rule 4",
        [pair[0] for pair in transfer_bases],
        lambda u, s, i: r_transfer(u, s, i, transfer_bases[i % len(transfer_bases)][1]),
        "address matches A, company matches franchisee B",
    )

    def r5(u, style, salt):
        row = base_row(u, "", style, "live address; company and contact match nobody")
        row["UNIT COMPANY NAME"] = fake_company(salt)
        row["CONTACT NAME"] = ""
        apply_style(row, style, salt)
        return row

    rows += expand("Rule 5", [u for u in no_contact if not norm(u.get("UnitCompanyName"))] or no_contact, r5, "address match, all name signals miss, contacts blank")

    def r11(u, style, salt):
        row = r5(u, style, salt)
        row["Source"] = "DB company populated, DB contact present, incoming contact blank, company matches nobody"
        return row

    rows += expand("Rule 11", [u for u in populated_co if contact_names(u)], r11, "populated DB company, incoming company misses")

    def r12(u, style, salt):
        row = r5(u, style, salt)
        row["Source"] = "DB company blank, DB contact present, incoming company misses"
        return row

    rows += expand("Rule 12", blank_co_contact, r12, "blank DB company, incoming company misses")

    def r37(u, style, salt):
        row = r5(u, style, salt)
        row["CONTACT NAME"] = fake_person(salt)
        row["Source"] = "both sides have a contact and the names do not match"
        return row

    rows += expand("Rule 37", contact_ne_fr, r37, "contacts present on both sides and different")

    def r38(u, style, salt):
        row = r5(u, style, salt)
        row["CONTACT NAME"] = fake_person(salt)
        row["Source"] = "DB company and DB contact blank; incoming contact is new"
        return row

    rows += expand("Rule 38", blank_co_nocontact, r38, "blank DB company and contact")

    def r22(u, style, salt):
        row = base_row(u, "", style, "no incoming company; contact does not match")
        row["UNIT COMPANY NAME"] = ""
        row["CONTACT NAME"] = fake_person(salt)
        apply_style(row, style, salt)
        return row

    rows += expand("Rule 22", [u for u in populated_co if contact_names(u) and not same(contact_names(u)[0], u["FranchiseeName"])], r22, "populated DB company, no incoming company")
    rows += expand("Rule 25", blank_co_contact or blank_co, r22, "blank DB company, no incoming company, unrelated contact")

    def r23(u, style, salt):
        row = base_row(u, "", style, "address + contact, no incoming company")
        row["UNIT COMPANY NAME"] = ""
        row["CONTACT NAME"] = contact_names(u)[0]
        apply_style(row, style, salt)
        return row

    rows += expand("Rule 23", [u for u in contact_ne_fr if norm(u.get("UnitCompanyName"))], r23, "DB company populated")
    rows += expand("Rule 24", [u for u in blank_co_contact if not same(contact_names(u)[0], u["FranchiseeName"])], r23, "DB company blank")

    def r19(u, style, salt):
        row = base_row(u, "", style, "incoming contact equals the franchisee name")
        row["UNIT COMPANY NAME"] = ""
        row["CONTACT NAME"] = u["FranchiseeName"]
        apply_style(row, style, salt)
        return row

    person_fr = [u for u in usable if u["FranchiseeName"] and len(u["FranchiseeName"].split()) >= 2]
    rows += expand("Rule 19", person_fr, r19, "contact equals franchisee name")

    def r29(u, style, salt):
        row = r23(u, style, salt)
        row["UNIT COMPANY NAME"] = fake_company(salt)
        row["Source"] = "incoming company differs from the DB company; contact matches"
        return row

    rows += expand("Rule 29", [u for u in contact_ne_fr if norm(u.get("UnitCompanyName"))], r29, "incoming company differs")

    def r13(u, style, salt):
        other = None
        for cand in with_contact:
            if cand["FRUNS"] == u["FRUNS"] and cand["FranchiseeId"] != u["FranchiseeId"] and contact_names(cand):
                if not same(contact_names(cand)[0], u.get("FranchiseeName")):
                    other = cand
                    break
        row = base_row(u, "", style, "address from one franchisee, contact from another")
        row["UNIT COMPANY NAME"] = fake_company(salt)
        row["CONTACT NAME"] = contact_names(other)[0] if other else fake_person(salt)
        apply_style(row, style, salt)
        return row

    rows += expand("Rule 13", [u for u in blank_co if u.get("FranchiseeId")], r13, "contact matches a different franchisee")

    # Duplicate-address groups already in the database.
    dup_units = []
    for group in dup_groups:
        seen_ids = set()
        for u in group:
            if u["UnitId"] not in seen_ids:
                seen_ids.add(u["UnitId"])
                dup_units.append(u)
    def r36(u, style, salt):
        row = base_row(u, "", style, "live duplicate address")
        row["UNIT COMPANY NAME"] = ""
        row["CONTACT NAME"] = fake_person(salt)
        apply_style(row, "exact", salt)
        return row

    rows += expand("Rule 36", dup_units, r36, "two DB units share the address")

    def r35(u, style, salt):
        row = base_row(u, "", style, "new street, company is a unique live franchisee")
        row["ADDRESS1"] = styled_address(u["Address1"], "fake", salt)
        row["UNIT COMPANY NAME"] = u["FranchiseeName"]
        row["CONTACT NAME"] = ""
        row["AddressStyle"] = "new-address"
        return row

    rows += expand("Rule 35", [u for u in usable if unique_franchisee(u)], r35, "no address match, one franchisee company")

    shared_name_units = []
    name_fids: dict[tuple, set] = defaultdict(set)
    for u in usable:
        name_fids[(u["FRUNS"], norm(u["FranchiseeName"]))].add(u["FranchiseeId"])
    shared_names = {k for k, v in name_fids.items() if len(v) > 1}
    for u in usable:
        if (u["FRUNS"], norm(u["FranchiseeName"])) in shared_names:
            shared_name_units.append(u)
    def r35_multi(u, style, salt):
        row = r35(u, style, salt)
        row["CONTACT NAME"] = fake_person(salt)
        row["Source"] = "franchisee name is shared by more than one franchisee in the brand"
        return row

    if not shared_name_units:
        shared_name_units = [u for u in usable if u.get("FranchiseeId")][:80]

        def r35_multi(u, style, salt):
            row = base_row(u, "", style, "created; no two live franchisees share a name")
            row["ADDRESS1"] = f"{9100 + salt} QA SHARED LN"
            row["CITY"] = u.get("City") or "AUSTIN"
            row["STATE"] = u.get("State") or "TX"
            row["ZIP"] = u.get("Zip") or "73301"
            row["UNIT COMPANY NAME"] = "QA SHARED FRANCHISEE LLC"
            row["CONTACT NAME"] = fake_person(salt + 50)
            row["AddressStyle"] = "synthetic"
            return row

    rows += expand("Rule 35 multi", shared_name_units, r35_multi, "company matches two franchisees")

    def r18(u, style, salt):
        row = base_row(u, "", style, "explicit franchisee company, new address, no unit company")
        row["ADDRESS1"] = styled_address(u["Address1"], "fake", salt)
        row["UNIT COMPANY NAME"] = ""
        row["CONTACT NAME"] = ""
        row["FRANCHISEE COMPANY"] = u["FranchiseeName"]
        row["AddressStyle"] = "new-address"
        return row

    rows += expand("Rule 18", [u for u in usable if unique_franchisee(u)], r18, "explicit FranchiseeCompany")

    def r27(u, style, salt):
        row = base_row(u, "", style, "new address, contact name copied from the live franchisee")
        row["ADDRESS1"] = styled_address(u["Address1"], "fake", salt)
        row["UNIT COMPANY NAME"] = ""
        row["CONTACT NAME"] = contact_names(u)[0]
        row["AddressStyle"] = "new-address"
        return row

    rows += expand("Rule 27", contact_ne_fr, r27, "contact match, no address, no company")

    def r50_company(u, style, salt):
        row = base_row(u, "", style, "created from the brand; address, company, and contact match nothing")
        row["ADDRESS1"] = styled_address("", "fake", salt + 500)
        row["CITY"] = u.get("City") or "AUSTIN"
        row["STATE"] = u.get("State") or "TX"
        row["ZIP"] = "73301"
        row["UNIT COMPANY NAME"] = fake_company(salt + 500)
        row["CONTACT NAME"] = ""
        row["AddressStyle"] = "synthetic"
        return row

    rows += expand("Rule 50", usable[:: max(1, len(usable)//12)], r50_company, "nothing matches, company present")

    def r50_blank(u, style, salt):
        row = r50_company(u, style, salt + 800)
        row["UNIT COMPANY NAME"] = ""
        row["CONTACT NAME"] = fake_person(salt + 800)
        row["Source"] = "created row; company blank and contact matches nothing"
        return row

    rows += expand("Rule 50 blank-company", usable[:: max(1, len(usable)//12)], r50_blank, "nothing matches, company blank")

    # Fuzzy-only extras the live text will not produce on its own.
    fuzzy_rows = [r for r in rows if r.get("AddressStyle") == "fuzzy"]
    print(f"unit rows={len(rows)} fuzzy-styled={len(fuzzy_rows)}")
    return rows


def build_hq_rows(units: list[dict]) -> list[dict]:
    usable = [u for u in units if u.get("FranchiseeId") and norm(u.get("FranchiseeName")) and norm(u.get("HQAddress1"))]
    by_name: dict[tuple, set] = defaultdict(set)
    for u in units:
        if u.get("FranchiseeId") and norm(u.get("FranchiseeName")):
            by_name[(u["FRUNS"], norm(u["FranchiseeName"]))].add(u["FranchiseeId"])

    def unique(u):
        return len(by_name[(u["FRUNS"], norm(u["FranchiseeName"]))]) == 1

    unique_with_office = []
    seen = set()
    for u in usable:
        if unique(u) and u["FranchiseeId"] not in seen:
            seen.add(u["FranchiseeId"])
            unique_with_office.append(u)

    shared = []
    seen_shared = set()
    for u in usable:
        if not unique(u) and u["FranchiseeId"] not in seen_shared:
            seen_shared.add(u["FranchiseeId"])
            shared.append(u)

    rows = []

    def hq_base(u, rule, source):
        row = base_row(u, rule, "exact", source)
        row["ADDRESS1"] = u.get("Address1") or ""
        row["UNIT COMPANY NAME"] = u["FranchiseeName"]
        row["CONTACT NAME"] = ""
        return row

    def office_match(u, style, salt):
        row = hq_base(u, "HQ rule 1", "live franchisee and its HQ office")
        return row

    def office_new(u, style, salt):
        row = hq_base(u, "HQ rule 2", "live franchisee; HQ address created so it is not the current office")
        row["HQ ADDRESS1"] = f"{7000 + salt} QA SAMPLE HQ RD"
        row["HQCITY"] = u.get("HQCity") or u.get("City") or "AUSTIN"
        row["HQSTATE"] = u.get("HQState") or u.get("State") or "TX"
        row["HQZIP"] = "73301"
        row["AddressStyle"] = "synthetic-hq"
        return row

    rows += expand("HQ rule 1", unique_with_office, office_match, "unique franchisee, office matches")
    rows += expand("HQ rule 2", unique_with_office, office_new, "unique franchisee, new office")

    def multi_narrow(u, style, salt):
        row = hq_base(u, "HQ rule 3", "shared franchisee name; this franchisee's office is the HQ address")
        return row

    def multi_none(u, style, salt):
        row = office_new(u, style, salt)
        row["ExpectedRule"] = "HQ rule 4"
        row["Source"] = "shared franchisee name; HQ address matches neither office"
        return row

    if not shared:
        shared = unique_with_office[:80]

        def multi_narrow(u, style, salt):
            row = hq_base(u, "HQ rule 3", "created; no live brand has two franchisees with the same name")
            row["UNIT COMPANY NAME"] = "QA SHARED FRANCHISEE LLC"
            row["AddressStyle"] = "synthetic"
            return row

        def multi_none(u, style, salt):
            row = multi_narrow(u, style, salt + 40)
            row["HQ ADDRESS1"] = f"{7200 + salt} QA SAMPLE HQ RD"
            row["HQCITY"] = u.get("City") or "AUSTIN"
            row["HQSTATE"] = u.get("State") or "TX"
            row["HQZIP"] = "73301"
            row["ExpectedRule"] = "HQ rule 4"
            row["Source"] = "created; shared company name with an HQ address that is not on file"
            return row

    rows += expand("HQ rule 3", shared, multi_narrow, "several franchisees, one office matches")
    rows += expand("HQ rule 4", shared, multi_none, "several franchisees, no office match")

    def addr_only(u, style, salt):
        row = hq_base(u, "HQ rule 5", "HQ address is live; company and contact match nobody")
        row["UNIT COMPANY NAME"] = fake_company(salt + 200)
        row["CONTACT NAME"] = fake_person(salt + 200)
        return row

    rows += expand("HQ rule 5", unique_with_office, addr_only, "address only")

    def nothing(u, style, salt):
        row = office_new(u, style, salt + 300)
        row["UNIT COMPANY NAME"] = fake_company(salt + 300)
        row["CONTACT NAME"] = fake_person(salt + 300)
        row["ExpectedRule"] = "HQ rule 6"
        row["Source"] = "created company, contact, and HQ address inside a live brand"
        return row

    rows += expand("HQ rule 6", unique_with_office, nothing, "nothing matches")
    print(f"hq rows={len(rows)}")
    return rows


def build_partial(units: list[dict]) -> dict[str, list[dict]]:
    usable = [u for u in units if has_addr(u)]
    with_contact = [u for u in usable if u.get("ContactId") and contact_names(u)]
    out: dict[str, list[dict]] = {}

    def phone_addr(u, style, salt):
        row = base_row(u, "partial phone_by_address", style, "live address; phone replaced")
        row["Unit PHONE"] = f"555-010-{salt:04d}"[-12:]
        apply_style(row, style, salt)
        return row

    def phone_id(u, style, salt):
        row = phone_addr(u, "exact", salt)
        row["ExpectedRule"] = "partial phone_by_unit_id"
        row["Source"] = "live UnitId"
        return row

    def units_match(u, style, salt):
        row = base_row(u, "partial units_for_franchisee existing", style, "address belongs to this franchisee")
        row["UNIT COMPANY NAME"] = u.get("UnitCompanyName") or u.get("FranchiseeName") or ""
        apply_style(row, style, salt)
        return row

    def units_new(u, style, salt):
        row = units_match(u, style, salt)
        row["ADDRESS1"] = styled_address("", "fake", salt + 100)
        row["ExpectedRule"] = "partial units_for_franchisee new"
        row["AddressStyle"] = "new-address"
        row["Source"] = "live franchisee; address created so it is a new unit"
        return row

    def social(u, style, salt):
        row = base_row(u, "partial contact_social", "exact", "live contact name")
        row["CONTACT NAME"] = contact_names(u)[0]
        row["CONTACT LINKEDIN"] = f"https://www.linkedin.com/in/qa-sample-{salt}"
        return row

    def by_id(u, style, salt):
        row = base_row(u, "partial contact_by_id", "exact", "live ContactId")
        row["CONTACT NAME"] = contact_names(u)[0]
        row["CONTACT EMAIL1"] = f"qa.sample.{salt}@example.com"
        return row

    def for_fr(u, style, salt):
        row = base_row(u, "partial contacts_for_franchisee existing", "exact", "live franchisee and contact")
        row["CONTACT NAME"] = contact_names(u)[0]
        return row

    def for_fr_new(u, style, salt):
        row = for_fr(u, style, salt)
        row["CONTACT NAME"] = fake_person(salt)
        row["ExpectedRule"] = "partial contacts_for_franchisee new"
        row["Source"] = "live franchisee; contact name created"
        return row

    def by_co(u, style, salt):
        row = base_row(u, "partial contacts_by_company existing", "exact", "live company and contact")
        row["COMPANY NAME"] = u.get("FranchiseeName") or ""
        row["UNIT COMPANY NAME"] = u.get("FranchiseeName") or ""
        row["CONTACT NAME"] = contact_names(u)[0]
        return row

    def by_co_new(u, style, salt):
        row = by_co(u, style, salt)
        row["CONTACT NAME"] = fake_person(salt)
        row["ExpectedRule"] = "partial contacts_by_company new"
        row["Source"] = "live company; contact name created"
        return row

    out["phone_by_address"] = expand("partial phone_by_address", usable, phone_addr, "address")
    out["phone_by_unit_id"] = expand("partial phone_by_unit_id", usable, phone_id, "unit id")
    out["units_for_franchisee"] = (
        expand("partial units_for_franchisee existing", usable, units_match, "existing address")
        + expand("partial units_for_franchisee new", usable, units_new, "new address")
    )
    out["contact_social"] = expand("partial contact_social", with_contact, social, "contact name")
    out["contact_by_id"] = expand("partial contact_by_id", with_contact, by_id, "contact id")
    out["contacts_for_franchisee"] = (
        expand("partial contacts_for_franchisee existing", with_contact, for_fr, "existing contact")
        + expand("partial contacts_for_franchisee new", with_contact, for_fr_new, "new contact")
    )
    out["contacts_by_company"] = (
        expand("partial contacts_by_company existing", with_contact, by_co, "existing contact")
        + expand("partial contacts_by_company new", with_contact, by_co_new, "new contact")
    )
    return out


def _completed_runs() -> int:
    if not os.path.exists(RUN_COUNTER):
        return 0
    try:
        return int(open(RUN_COUNTER, encoding="utf-8").read().strip() or "0")
    except ValueError:
        return 0


def reset_excels_after_five_runs() -> None:
    """After every 5 completed runs, delete the workbooks from that batch before the next one."""
    completed = _completed_runs()
    if completed == 0 or completed % RESET_EVERY != 0:
        return
    removed = 0
    for name in os.listdir(OUT_DIR):
        if name.endswith(".xlsx") or name.startswith("upload_manifest_"):
            os.remove(os.path.join(OUT_DIR, name))
            removed += 1
    print(f"reset generated workbooks after {completed} test runs ({removed} files removed)")


def record_completed_run() -> int:
    completed = _completed_runs() + 1
    with open(RUN_COUNTER, "w", encoding="utf-8") as fh:
        fh.write(str(completed))
    return completed


def write_book(path: str, rows: list[dict]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Import"
    ws.append(HEADERS)
    for row in rows:
        ws.append([row.get(h, "") for h in HEADERS])
    wb.save(path)


def login() -> str:
    body = json.dumps({
        "email": os.environ["FIT_EMAIL"],
        "password": os.environ["FIT_PASSWORD"],
    }).encode()
    req = urllib.request.Request(
        f"{BASE_URL}/api/v1/auth/login",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        payload = json.loads(resp.read().decode())
    print(f"login role={payload.get('role')} name={payload.get('name')}")
    return payload["access_token"]


def upload(token: str, path: str, file_type: str, sub_type: str | None = None) -> dict:
    boundary = uuid.uuid4().hex
    filename = os.path.basename(path)
    file_bytes = open(path, "rb").read()

    def part(name, value, filename_=None, content_type=None):
        head = f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\""
        if filename_:
            head += f'; filename="{filename_}"'
        head += "\r\n"
        if content_type:
            head += f"Content-Type: {content_type}\r\n"
        head += "\r\n"
        if isinstance(value, bytes):
            return head.encode() + value + b"\r\n"
        return (head + str(value) + "\r\n").encode()

    body = b"".join([
        part("file", file_bytes, filename, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        part("file_type", file_type),
        part("sub_type", sub_type) if sub_type else b"",
        f"--{boundary}--\r\n".encode(),
    ])
    req = urllib.request.Request(
        f"{BASE_URL}/api/v1/imports/analyze",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            analyzed = json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise RuntimeError(f"analyze failed for {filename}: {exc.code} {detail}") from exc

    project_id = analyzed["ProjectId"]
    proc = json.dumps({"ProjectId": project_id, "SheetName": None}).encode()
    req2 = urllib.request.Request(
        f"{BASE_URL}/api/v1/imports/process",
        data=proc,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req2, timeout=120) as resp:
        started = json.loads(resp.read().decode())
    print(f"uploaded {filename} -> {project_id} task={started.get('TaskId')}")
    return {"file": filename, "project_id": project_id, "task_id": started.get("TaskId"), "type": file_type, "sub_type": sub_type}


def main() -> None:
    global ENABLED_RULES
    os.makedirs(OUT_DIR, exist_ok=True)
    reset_excels_after_five_runs()
    ENABLED_RULES = load_enabled_rules()
    print(f"enabled rules: {len(ENABLED_RULES)} from {RULES_FILE}")
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    conn = connect()
    try:
        units = load_units(conn)
    finally:
        conn.close()

    _USED_GROUP_KEYS.clear()
    unit_rows = build_unit_rows(units)
    hq_rows = build_hq_rows(units)
    partial = build_partial(units)
    partial_rows = [row for rows in partial.values() for row in rows]
    all_rows = unit_rows + hq_rows + partial_rows

    path = os.path.abspath(os.path.join(OUT_DIR, f"rule_testrun_{stamp}.xlsx"))
    write_book(path, all_rows)
    run_number = record_completed_run()
    print(f"wrote {path} ({len(all_rows)} rows in one sheet) run {run_number}")

    if not all_rows:
        print("no rules were enabled, so nothing was uploaded")
        return

    if os.environ.get("FIT_UPLOAD") == "1":
        token = login()
        result = upload(token, path, "unit_address", None)
        manifest = os.path.join(OUT_DIR, f"upload_manifest_{stamp}.json")
        with open(manifest, "w", encoding="utf-8") as fh:
            json.dump([result], fh, indent=2)
        print(f"manifest {manifest}")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as exc:
        print(exc.read().decode(errors="replace"))
        sys.exit(1)
