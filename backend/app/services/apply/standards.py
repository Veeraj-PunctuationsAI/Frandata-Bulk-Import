"""
app/services/apply/standards.py
---------------------------------
FranData entry standards -- applied just before writing to the live DB.
Uses the matching normalizer for blank detection and whitespace collapse.
"""
from __future__ import annotations

import re
import unicodedata

from app.matching.normalizer import is_blank, _RE_WS
from app.enums import ContactField


# -- Core helper ---------------------------------------------------------------

def _upper(val) -> str:
    """ASCII-safe uppercase; returns "" for blank values."""
    if is_blank(val):
        return ""
    s = unicodedata.normalize("NFKD", str(val)).encode("ascii", "ignore").decode("ascii")
    return _RE_WS.sub(" ", s).strip().upper()


# -- Company / Franchisee name -------------------------------------------------

_RE_CO_PUNCT = re.compile(r"[.,]")

def clean_company(val) -> str:
    """Uppercase; remove periods and commas. ABC, INC. -> ABC INC"""
    return _RE_WS.sub(" ", _RE_CO_PUNCT.sub("", _upper(val))).strip()


# -- Contact name --------------------------------------------------------------

_STRIP_WORDS = {
    "DR", "MR", "MRS", "MS", "MISS", "PROF", "REV",           # titles
    "PHD", "MD", "JD", "MBA", "DDS", "DO", "RN", "ESQ", "CPA", # degrees
}
_RE_CT_PUNCT = re.compile(r'[.,"\x27]')

def clean_contact_name(val) -> str:
    """Strip titles/degrees/punctuation; uppercase. Keep JR/SR/II/III/IV."""
    s = _RE_CT_PUNCT.sub("", _upper(val))
    return " ".join(t for t in s.split() if t not in _STRIP_WORDS)


# -- Address -------------------------------------------------------------------

_STREET_TO_ABBR = {
    "AVENUE": "AVE", "BOULEVARD": "BLVD", "DRIVE": "DR",  "ROAD": "RD",
    "STREET": "ST",  "LANE": "LN",       "COURT": "CT",  "PARKWAY": "PKWY",
    "TERRACE": "TER","HIGHWAY": "HWY",   "CIRCLE": "CIR","PLACE": "PL",
    "TRAIL": "TRL",  "SQUARE": "SQ",     "CROSSING": "XING",
    "EXPRESSWAY": "EXPY", "FREEWAY": "FWY",
}
_DIR_TO_ABBR = {
    "NORTH": "N", "SOUTH": "S", "EAST": "E",  "WEST": "W",
    "NORTHEAST": "NE", "NORTHWEST": "NW", "SOUTHEAST": "SE", "SOUTHWEST": "SW",
}
_ADDR2_MAP   = {"APARTMENT": "APT", "SUITE": "STE", "FLOOR": "FL", "ROOM": "RM"}
_RE_ADDR_PUNCT  = re.compile(r"[.,]")
_RE_SUITE_STRIP = re.compile(r"\b(APT|APARTMENT|STE|SUITE|FL|FLOOR|RM|ROOM|UNIT|#)\b[\s\w]*$", re.I)
_RE_HASH        = re.compile(r"#\s*")


def _abbrev(tokens: list, table: dict) -> list:
    return [table.get(t, t) for t in tokens]


def clean_address1(val) -> str:
    s = _RE_SUITE_STRIP.sub("", _RE_ADDR_PUNCT.sub("", _upper(val))).strip()
    return " ".join(_abbrev(_abbrev(s.split(), _STREET_TO_ABBR), _DIR_TO_ABBR))


def clean_address2(val) -> str:
    s = _RE_HASH.sub("", _RE_ADDR_PUNCT.sub("", _upper(val)))
    return " ".join(_abbrev(s.split(), _ADDR2_MAP))


def clean_city(val)  -> str: return _RE_ADDR_PUNCT.sub("", _upper(val)).strip()
def clean_state(val) -> str: return re.sub(r"[^A-Z]", "", _upper(val))[:2]
def clean_zip(val)   -> str:
    s = re.sub(r"\D", "", str(val or ""))[:5]
    return s.zfill(5) if s else ""


# -- Phone / ext ---------------------------------------------------------------

_RE_NON_DIGIT = re.compile(r"\D")

def clean_phone(val) -> str:
    """XXX-XXX-XXXX. Returns "" if not exactly 10 digits."""
    d = _RE_NON_DIGIT.sub("", str(val or ""))
    if len(d) == 11 and d[0] == "1": d = d[1:]
    return f"{d[:3]}-{d[3:6]}-{d[6:]}" if len(d) == 10 else ""

def clean_ext(val) -> str: return _RE_NON_DIGIT.sub("", str(val or ""))


# -- Email / website / LinkedIn ------------------------------------------------

_RE_EMAIL    = re.compile(r"^[^@]+@[^@]+\.[^@]+$")
_RE_PROTOCOL = re.compile(r"^HTTPS?://", re.I)
_RE_QUERY    = re.compile(r"\?.*$")

def clean_email(val) -> str:
    s = _upper(val)
    return s if _RE_EMAIL.match(s) else ""

def clean_website(val) -> str:
    s = _RE_PROTOCOL.sub("", _upper(val))
    return ("WWW." + s) if s and not s.startswith("WWW.") else s

def clean_linkedin(val) -> str:
    s = _RE_QUERY.sub("", _RE_PROTOCOL.sub("", _upper(val)))
    if "LINKEDIN.COM" not in s: return ""
    return ("WWW." + s) if not s.startswith("WWW.") else s


# -- Master sanitizer ----------------------------------------------------------

def sanitize_record(data: dict) -> dict:
    """
    Apply all FranData entry standards to a flat record dict.
    Returns a new dict; all keys not explicitly mapped are left unchanged.
    """
    out = dict(data)

    for k in ("FranchiseeCompany", "UnitCompanyName"):
        if k in out: out[k] = clean_company(out[k])

    if "BrandName" in out: out["BrandName"] = _upper(out["BrandName"])

    for k in (ContactField.NAME, "ContactName"):
        if k in out: out[k] = clean_contact_name(out[k])

    if "Contacts" in out and isinstance(out["Contacts"], list):
        sanitized_contacts = []
        for c in out["Contacts"]:
            if isinstance(c, dict):
                c_clean = dict(c)
                if ContactField.NAME in c_clean:
                    c_clean[ContactField.NAME] = clean_contact_name(c_clean[ContactField.NAME])
                if ContactField.PHONE1 in c_clean:
                    c_clean[ContactField.PHONE1] = clean_phone(c_clean[ContactField.PHONE1])
                if ContactField.PHONE2 in c_clean:
                    c_clean[ContactField.PHONE2] = clean_phone(c_clean[ContactField.PHONE2])
                if ContactField.PHONE_EXT in c_clean:
                    c_clean[ContactField.PHONE_EXT] = clean_ext(c_clean[ContactField.PHONE_EXT])
                if ContactField.EMAIL1 in c_clean:
                    c_clean[ContactField.EMAIL1] = clean_email(c_clean[ContactField.EMAIL1])
                if ContactField.EMAIL2 in c_clean:
                    c_clean[ContactField.EMAIL2] = clean_email(c_clean[ContactField.EMAIL2])
                if ContactField.LINKEDIN in c_clean:
                    c_clean[ContactField.LINKEDIN] = clean_linkedin(c_clean[ContactField.LINKEDIN])
                sanitized_contacts.append(c_clean)
        out["Contacts"] = sanitized_contacts

    for k in ("Address1", "HQAddress1"):
        if k in out: out[k] = clean_address1(out[k])

    for k in ("Address2", "HQAddress2"):
        if k in out: out[k] = clean_address2(out[k])

    for k in ("City", "HQCity"):
        if k in out: out[k] = clean_city(out[k])

    for k in ("State", "HQState"):
        if k in out: out[k] = clean_state(out[k])

    for k in ("Zip", "HQZip"):
        if k in out: out[k] = clean_zip(out[k])

    for k in ("UnitPhone", "UnitPhone2", "Phone1", "Phone2",
              "ContactPhone1", "ContactPhone2",
              "HQPhone1", "HQPhone2",
              "FranchiseePhone1", "FranchiseePhone2"):
        if k in out: out[k] = clean_phone(out[k])

    for k in ("UnitPhoneExt", "ContactPhoneExt",
              "HQPhoneExt", "Ext1", "FranchiseeExt1"):
        if k in out: out[k] = clean_ext(out[k])

    for k in ("UnitEmail", "Email", "ContactEmail1", "ContactEmail2",
              "HQEmail", "FranchiseeEmail"):
        if k in out: out[k] = clean_email(out[k])

    for k in ("HQWebsite", "Website", "FranchiseeWebsite"):
        if k in out: out[k] = clean_website(out[k])

    for k in ("FranchiseeLinkedIn", "ContactLinkedIn"):
        if k in out: out[k] = clean_linkedin(out[k])

    for k in ("SourceId", "UnitStoreId", "Program"):
        if out.get(k): out[k] = _upper(out[k])

    return out
