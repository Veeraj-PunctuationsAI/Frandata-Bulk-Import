"""
app/matching/normalizer.py
──────────────────────────
Text-normalisation helpers used by the matching pipeline.
"""
from __future__ import annotations
import re
import unicodedata


# ── Blank detection ───────────────────────────────────────────────────────────

BLANK_SYNONYMS: frozenset[str] = frozenset(
    ["", "blank", "na", "n/a", "none", "null", "nil", "-", "--", "nan"]
)


def is_blank(val) -> bool:
    """Return True if the value should be treated as missing."""
    if val is None:
        return True
    return str(val).strip().lower() in BLANK_SYNONYMS


_RE_WS           = re.compile(r"\s+")
_RE_ORDINALS     = re.compile(r'\b(\d+)(st|nd|rd|th)\b')
_RE_HASH_SUITE   = re.compile(r"#\s*([a-z0-9]+)")
_RE_STE          = re.compile(r"\bste\.?\b")
_RE_APT          = re.compile(r"\bapt\.?\b")
_RE_UNIT_WORD    = re.compile(r"\bunit\b")
_RE_BLDG         = re.compile(r"\bbldg\.?\b")
_RE_BUILDING     = re.compile(r"\bbuilding\b")
# FL / FLR / FLOOR are stripped entirely (not converted to 'suite') so that
# "2 FLOOR" and the bare "2" stored in many DB records both normalize to "2".
_RE_FLOOR_WORDS  = re.compile(r"\bflr?\b|\bfloor\b")
_RE_RM           = re.compile(r"\brm\.?\b")
_RE_ROOM         = re.compile(r"\broom\b")
_RE_SPC          = re.compile(r"\bspc\.?\b")
_RE_DEPT         = re.compile(r"\bdept\.?\b")
_RE_LOT          = re.compile(r"\blot\b")
_RE_STOP         = re.compile(r"\bstop\b")
_RE_TRLR         = re.compile(r"\btrlr?\.?\b")
_RE_TRAILER      = re.compile(r"\btrailer\b")
_RE_ADDR_PUNCT   = re.compile(r"[^a-z0-9\s]")

# Digit-(hyphen/dash)-digit: "104-21" and "104\u201021" → "10421".
# Must run BEFORE _RE_ADDR_PUNCT so the hyphen is removed, not replaced with space.
_RE_DIGIT_DASH_DIGIT = re.compile(
    r"(\d)[\-\u2010\u2011\u2012\u2013\u2014\u2015\u2212](\d)"
)

# Trailing bare suite keyword with no identifier following it.
# Handles "466 49 ST APT" → APT→suite → strip trailing → "466 49 street".
_RE_TRAILING_SUITE = re.compile(r",?\s*\bsuite\s*$")

# Unicode fancy dashes / hyphens → ASCII hyphen
_RE_UNICODE_DASHES = re.compile(
    r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212\uff0d\ufe58\ufe63]"
)

_RE_HASH_STREET = re.compile(
    r"#\s*(\d+)\s*\b(hwy|highway|rd|road|st|street|ave|av|avenue|blvd|boulevard|dr|drive|ct|court|cir|circle|pl|place|ln|lane|pkwy|parkway|fwy|freeway|sq|square|ter|terr|terrace|trl|trail|way|xing|crossing|expy|expressway)\b",
    re.IGNORECASE
)

_WORDS_TO_DIGITS = {
    "one": "1", "first": "1",
    "two": "2", "second": "2",
    "three": "3", "third": "3",
    "four": "4", "fourth": "4",
    "five": "5", "fifth": "5",
    "six": "6", "sixth": "6",
    "seven": "7", "seventh": "7",
    "eight": "8", "eighth": "8",
    "nine": "9", "ninth": "9",
    "ten": "10", "tenth": "10",
    "eleven": "11", "eleventh": "11",
    "twelve": "12", "twelfth": "12",
    "thirteen": "13", "thirteenth": "13",
    "fourteen": "14", "fourteenth": "14",
    "fifteen": "15", "fifteenth": "15",
    "sixteen": "16", "sixteenth": "16",
    "seventeen": "17", "seventeenth": "17",
    "eighteen": "18", "eighteenth": "18",
    "nineteen": "19", "nineteenth": "19",
    "twenty": "20", "twentieth": "20",
}

_RE_WORDS_TO_DIGITS = re.compile(
    r"\b(" + "|".join(_WORDS_TO_DIGITS.keys()) + r")\b",
    re.IGNORECASE
)

# ── Street-type abbreviation table ───────────────────────────────────────────
_STREET_ABBR: dict[str, str] = {
    r"\bst\b":    "street",
    r"\bave\b":   "avenue",
    r"\bav\b":    "avenue",
    r"\bblvd\b":  "boulevard",
    r"\bdr\b":    "drive",
    r"\bct\b":    "court",
    r"\bcir\b":   "circle",
    r"\bpl\b":    "place",
    r"\bln\b":    "lane",
    r"\brd\b":    "road",
    r"\bhwy\b":   "highway",
    r"\bpkwy\b":  "parkway",
    r"\bfwy\b":   "freeway",
    r"\bsq\b":    "square",
    r"\bter\b":   "terrace",
    r"\bterr\b":  "terrace",
    r"\btrl\b":   "trail",
    r"\bway\b":   "way",
    r"\bxing\b":  "crossing",
    r"\bexpy\b":  "expressway",
    r"\bft\b":    "fort",
    r"\bmnt\b":   "mount",
    r"\bmt\b":    "mount",
    r"\bn\b":     "north",
    r"\bs\b":     "south",
    r"\be\b":     "east",
    r"\bw\b":     "west",
    r"\bne\b":    "northeast",
    r"\bnw\b":    "northwest",
    r"\bse\b":    "southeast",
    r"\bsw\b":    "southwest",
}
_COMPILED_STREET_ABBR: list[tuple[re.Pattern, str]] = [
    (re.compile(pattern), replacement)
    for pattern, replacement in _STREET_ABBR.items()
]

_RE_CO_PUNCT   = re.compile(r"[,.'\"]")   # noqa: Q000
_RE_AMPERSAND  = re.compile(r'\s*&\s*')
_RE_THE        = re.compile(r'^the\s+')
_RE_POSSESSIVE = re.compile(r"s(\s+)(llc|inc|corp|ltd|co)")
_RE_DESCRIPTIVE = re.compile(r"\b(restaurant|enterprises?|group)\b")

_RE_CT_QUOTES  = re.compile(r'["\']')
_RE_CT_PUNCT   = re.compile(r"[^a-z0-9\s]")
# Hyphens in contact names: strip (not space) so SINCHI-MEJIA == SINCHIMEJIA
_RE_CT_HYPHENS = re.compile(r"[\-\u2010\u2011\u2012\u2013\u2014\u2015]")

_RE_SPLIT_CT   = re.compile(r"[/,]")

# ── Secondary-address fallback regex ─────────────────────────────────────────
# Used by strip_secondary_address() as a fallback inside normalize_address_base()
# when parse_address() returns None. Covers USPS designators, hash-prefix,
# bare letter+digit unit IDs, and floor-number patterns.
_RE_SECONDARY_ADDRESS = re.compile(
    r"(?:"
    # Designator followed by unit identifier: "STE 304", "APT B", "FLOOR 2"
    r"\b(?:ste|suite|apt|apartment|unit|bldg|building|fl|flr|floor|rm|room|"
    r"spc|space|pmb|dept|lot|stop|trlr?|trailer)\.?\s+\S+"
    # Number followed by floor word: "2 FLOOR", "1st FL", "4 FLR"
    r"|\b\d+(?:st|nd|rd|th)?\s+(?:floor|fl|flr)\b"
    # Bare designator at end of string (no unit number follows): "APT", "STE"
    r"|\b(?:ste|suite|apt|apartment|unit|bldg|building|fl|flr|floor|rm|room|"
    r"spc|space|pmb|dept|lot|stop|trlr?|trailer)\.?\s*$"
    # Hash-prefix unit: "#304", "# A2"
    r"|#\s*[a-z0-9]+"
    # Bare letter+digit unit: "B10", "A2"
    r"|\b[a-z]\d+\b"
    # Digit range unit: "2789-101"
    r"|\b\d{3,4}-\d{3,4}\b"
    r")",
    re.IGNORECASE,
)

# Bare single-letter unit designator — only used in the fallback path of
# normalize_address_base() after secondary designators have been stripped.
_RE_BARE_SINGLE_LETTER = re.compile(r"\b[a-z]\b")


def _unicode_prep(s: str) -> str:
    """
    Normalize Unicode before matching:
    1. NFKD decomposition (handles composed/ligature characters).
    2. Replace fancy Unicode dashes (em-dash, en-dash, figure dash, \u2010 …)
       with ASCII hyphen-minus so subsequent digit-hyphen-digit stripping works.
    """
    s = unicodedata.normalize("NFKD", s)
    s = _RE_UNICODE_DASHES.sub("-", s)
    return s


def _preprocess_address_string(s: str) -> str:
    s = _unicode_prep(s.strip().lower())
    s = _RE_HASH_STREET.sub(r"number \1 \2", s)
    s = _RE_WORDS_TO_DIGITS.sub(lambda m: _WORDS_TO_DIGITS[m.group(0).lower()], s)
    return s


_ENTITY_TYPES = [
    "llc", "pllc", "lllp", "llp", "lp", "pc",
    "inc", "incorporated", "corp", "corporation",
    "ltd", "limited", "co", "company",
]
_RE_ENTITY = {
    e: re.compile(rf"(\w)({e})(\s|$)")
    for e in _ENTITY_TYPES
}
_ENTITY_STANDARDIZE = {
    "incorporated": "inc",
    "corporation":  "corp",
    "limited liability company":             "llc",
    "limited liability co":                  "llc",
    "professional limited liability company": "pllc",
}
_RE_TRAILING_ENTITY = re.compile(
    rf"\b(?:{'|'.join(_ENTITY_TYPES)})\b\s*$",
    re.IGNORECASE
)



# ── Public normalizers ────────────────────────────────────────────────────────

def raw_prep(val: str) -> str:
    """
    Pass 1 — minimal cleaning for raw-exact comparison.
    Lowercase + collapse whitespace only. No abbreviation expansion.
    Unicode normalization ensures fancy dashes don't block exact matches.
    """
    if is_blank(val):
        return ""
    s = _unicode_prep(str(val).strip().lower())
    return _RE_WS.sub(" ", s)


def normalize_address(val) -> str:
    """
    Pass 2 — full address normalisation.
    Expands ordinals, suite markers, street-type abbreviations, removes punctuation.

    Key behaviours
    --------------
    * FL / FLR / FLOOR are STRIPPED (not converted to 'suite') so that
      '24917 NERN BLVD 2 FLOOR' and '24917 NERN BLVD 2' both normalise to
      the same string.  The floor number itself is preserved.
    * Digit-hyphen-digit is collapsed without a space: '104-21' → '10421',
      '104\u201021' (unicode hyphen) → '10421'.  Must happen before the
      generic punctuation removal that would otherwise insert a space.
    * A trailing bare 'suite' keyword (no unit number follows) is stripped so
      that '466 49 ST APT' (APT→suite, nothing after) matches '466 49 ST'.
    * All other suite designators (STE, APT, UNIT, BLDG, RM, SPC …) are still
      converted to 'suite' for normalize_address_base() to strip uniformly.
    """
    if is_blank(val):
        return ""
    s = _preprocess_address_string(str(val))
    # Collapse digit-hyphen-digit BEFORE ordinal / punct removal.
    # Repeat until stable (handles "104-21-3" → "10421-3" → "104213").
    while _RE_DIGIT_DASH_DIGIT.search(s):
        s = _RE_DIGIT_DASH_DIGIT.sub(r"\1\2", s)
    # Strip FLOOR words entirely so "2 FLOOR" → "2" and "FLOOR 2" → "2".
    s = _RE_FLOOR_WORDS.sub("", s)
    s = _RE_ORDINALS.sub(r"\1", s)
    s = _RE_HASH_SUITE.sub(r"suite \1", s)
    # Normalise remaining secondary-address designators to 'suite'.
    for _re in (
        _RE_STE, _RE_APT, _RE_UNIT_WORD,
        _RE_BLDG, _RE_BUILDING,
        _RE_RM, _RE_ROOM,
        _RE_SPC,
        _RE_DEPT,
        _RE_LOT,
        _RE_STOP,
        _RE_TRLR, _RE_TRAILER,
    ):
        s = _re.sub("suite", s)
    # Strip trailing bare 'suite' (no unit number follows).
    # e.g. "466 49 st suite" → "466 49 st"
    s = _RE_TRAILING_SUITE.sub("", s)
    s = _RE_ADDR_PUNCT.sub(" ", s)
    # Expand street-type abbreviations AFTER punctuation removal so the
    # word-boundary anchors work correctly (no trailing dots).
    for pattern, replacement in _COMPILED_STREET_ABBR:
        s = pattern.sub(replacement, s)
    return _RE_WS.sub(" ", s).strip()


def strip_secondary_address(val: str) -> str:
    """
    Remove all secondary-address components from a raw address string.
    Handles USPS designators (STE, APT, UNIT, BLDG, FL, RM …), hash-prefix
    (#304, # A2), and bare unit-IDs (B10, A2) that have no explicit designator.
    Called by normalize_address_base() BEFORE normalization so abbreviation
    expansion and punctuation removal never see secondary tokens.
    """
    s = _preprocess_address_string(str(val))
    return _RE_WS.sub(" ", _RE_SECONDARY_ADDRESS.sub("", s)).strip()


def normalize_address_base(val) -> str:
    """
    Pass 2.5 — strip ALL secondary-address components then fully normalise.
    By stripping on the raw string first (before abbreviation expansion and
    punctuation removal) every variant resolves cleanly:
      '630 HOOVER ST NE'          == '630 HOOVER ST NE STE A'
      '6225 HARRISON DR #6'       == '6225 HARRISON DR STE 6'
      '1420 DONELSON PIKE B10'    == '1420 DONELSON PIKE STE B10'
      '514 DANIELS ST #304'       == '514 DANIELS ST STE 304'
      '1750 PRAIRIE CITY RD STE 130 PMB 210' == '1750 PRAIRIE CITY RD STE 130'
      '2789 DEL MONTE ST B'       == '2789 DEL MONTE ST'
    """
    if is_blank(val):
        return ""
    # Step 1: strip known secondary designators on raw string (STE, APT, PMB, #N, B10 …)
    s = normalize_address(strip_secondary_address(str(val)))
    # Step 2: strip remaining bare single-letter unit designators (e.g. 'B' in
    # '2789 DEL MONTE ST B').  Safe here because normalize_address() has already
    # expanded directionals: N→north, S→south, E→east, W→west, so those are
    # multi-character and will NOT be removed by this pattern.
    return _RE_WS.sub(" ", _RE_BARE_SINGLE_LETTER.sub("", s)).strip()


def normalize_company(val) -> str:
    """
    Pass 2 — company name normalisation.
    Standardises entity suffixes, ampersands, possessives.
    Strips trailing corporate entity suffixes (llc, inc, corp, etc.).
    """

    if is_blank(val):
        return ""
    s = _unicode_prep(str(val).strip().lower())
    s = s.replace("-", " ")
    s = _RE_CO_PUNCT.sub("", s)
    s = _RE_AMPERSAND.sub(" and ", s)
    for entity, pat in _RE_ENTITY.items():
        s = pat.sub(r"\1 \2\3", s)
    for long_form, short_form in _ENTITY_STANDARDIZE.items():
        s = s.replace(long_form, short_form)
    s = _RE_THE.sub("", s)
    s = _RE_POSSESSIVE.sub(r"\1\2", s)
    s = _RE_DESCRIPTIVE.sub("", s)

    # Strip trailing corporate entity suffixes (e.g. "huddle again ky llc" -> "huddle again ky")
    s = _RE_WS.sub(" ", s).strip()
    while True:
        next_s = _RE_TRAILING_ENTITY.sub("", s).strip()
        if next_s == s:
            break
        s = next_s

    return _RE_WS.sub(" ", s).strip()





def normalize_zip(val) -> str:
    """
    Normalise a US ZIP code to exactly 5 digits by left-padding with zeros.
    '2766' → '02766', '10001' → '10001', '10001-1234' → '10001'.
    Non-digit / blank values are returned as-is (trimmed).
    """
    if is_blank(val):
        return ""
    v = str(val).strip()
    # Strip ZIP+4 suffix
    v = v.split("-")[0].strip()
    # Pad pure-digit short zips (e.g. 4-digit NE zips)
    if v.isdigit() and len(v) < 5:
        v = v.zfill(5)
    return v


def normalize_contact(val) -> str:
    """
    Pass 2 — contact name normalisation.
    Strips quotes (handles nicknames like SHITAL "RON" CHEEMA).
    Hyphens are stripped (not replaced with space) so that
    'SINCHI-MEJIA' and 'SINCHIMEJIA' normalise identically.
    Tokens are sorted alphabetically so that 'DENFELD KEN' and 'KEN DENFELD'
    both normalise to the same form — word order is not meaningful in a name.
    """
    if is_blank(val):
        return ""
    s = _unicode_prep(str(val).strip().lower())
    s = _RE_CT_QUOTES.sub("", s)
    # Strip hyphens WITHOUT a space so hyphenated names join into one token.
    s = _RE_CT_HYPHENS.sub("", s)
    s = _RE_CT_PUNCT.sub(" ", s)
    s = _RE_WS.sub(" ", s).strip()
    # Sort tokens so "LAST FIRST" == "FIRST LAST" at NORM_EXACT (Pass 2).
    return " ".join(sorted(s.split()))


def split_contacts(val) -> list[str]:
    """Split 'Name1 / Name2' or 'Name1, Name2' into individual names."""
    if is_blank(val):
        return []
    return [c.strip() for c in _RE_SPLIT_CT.split(str(val)) if c.strip()]