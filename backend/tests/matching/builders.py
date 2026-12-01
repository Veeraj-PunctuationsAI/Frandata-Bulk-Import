"""Row builders for rule-engine tests (see Rule_Test_Cases.xlsx)."""
from __future__ import annotations


# Three addresses that never match each other.
ADDR_X = {"Address1": "100 MAIN ST", "City": "SPRINGFIELD", "State": "IL", "Zip": "62701"}
ADDR_Y = {"Address1": "500 OAK AVE", "City": "DENVER", "State": "CO", "Zip": "80202"}
ADDR_Z = {"Address1": "900 PINE RD", "City": "AUSTIN", "State": "TX", "Zip": "73301"}
ADDR_W = {"Address1": "77 ELM ST", "City": "BOISE", "State": "ID", "Zip": "83702"}


def addr(a1: str, city: str = "SPRINGFIELD", state: str = "IL", zip_: str = "62701") -> dict:
    return {"Address1": a1, "City": city, "State": state, "Zip": zip_}


def incoming(address: dict, company: str = "", contact: str = "", **extra) -> dict:
    row = dict(address)
    row["UnitCompanyName"] = company
    row["ContactName"] = contact
    row.update(extra)
    return row


_uid = iter(range(1, 10_000))


def unit(fid, address: dict, uco: str = "", fco: str = "", contact: str = "", uid=None, **extra) -> dict:
    row = dict(address)
    row.update({
        "UnitId": uid if uid is not None else next(_uid),
        "FranchiseeId": fid,
        "UnitCompanyName": uco,
        "FranchiseeCompany": fco,
        "ContactName": contact,
    })
    row.update(extra)
    return row




def slug_num(result) -> str:
    return result.rule_slug.split("_", 1)[0]


class FakeCtx:
    """
    Minimal stand-in for MatchContext with hand-set scores, so a rule can be
    tested at an exact score (87 vs 90, 74 vs 75) without hunting for strings.

    units: list of SimpleNamespace with match_key, franchisee_id, unit_company,
           franchisee_company, contact.
    Buckets are sets of match_keys; score dicts are match_key -> int.
    """

    def __init__(self, *, incoming, units, addr=(), company=(), franchisee=(), contact=(),
                 addr_scores=None, unit_company_scores=None, franchisee_company_scores=None,
                 contact_scores=None, contact_vs_franchisee_scores=None,
                 company_vs_franchisee_scores=None, hq_phone=(), thresholds=None):
        from types import SimpleNamespace
        from app.enums import MatchPass
        from app.matching.matchers import MatchThresholds

        self.incoming = SimpleNamespace(**{"company": "", "franchisee": "", "contacts": [], **incoming})
        self.db = list(units)
        by_key = {u.match_key: u for u in self.db}
        self.addr_matches = [by_key[k] for k in addr]
        self.company_matches = [by_key[k] for k in company]
        self.franchisee_matches = [by_key[k] for k in franchisee]
        self.contact_matches = [by_key[k] for k in contact]
        self.addr_id_set = frozenset(addr)
        self.company_id_set = frozenset(company)
        self.franchisee_id_set = frozenset(franchisee)
        self.contact_id_set = frozenset(contact)
        self.hq_phone_set = frozenset(hq_phone)
        self.addr_scores = dict(addr_scores or {k: 100 for k in addr})
        self.unit_company_scores = dict(unit_company_scores or {})
        self.franchisee_company_scores = dict(franchisee_company_scores or {})
        self.contact_scores = dict(contact_scores or {})
        self.contact_vs_franchisee_scores = dict(contact_vs_franchisee_scores or {})
        self.company_vs_franchisee_scores = dict(company_vs_franchisee_scores or {})
        self.thresholds = thresholds or MatchThresholds(address=92, company=88, contact=85, fuzzy_confirm_min=90)
        self.addr_match_pass = MatchPass.RAW_EXACT
        self.ai_candidates = list(self.db)
        self._MatchPass = MatchPass

    def addr_score(self, u):
        return self.addr_scores.get(u.match_key, 0)

    def contact_score(self, u):
        return self.contact_scores.get(u.match_key, 0)

    def company_score(self, u):
        return max(self.unit_company_scores.get(u.match_key, 0), self.franchisee_company_scores.get(u.match_key, 0))

    def unit_worst_pass(self, u):
        return self._MatchPass.RAW_EXACT


def ns_unit(key, fid, uco="", fco="", contact=""):
    from types import SimpleNamespace
    return SimpleNamespace(match_key=key, unit_id=key, franchisee_id=fid, unit_company=uco,
                           franchisee_company=fco, contact=contact, contacts_list=[contact] if contact else [])
