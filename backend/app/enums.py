
from enum import Enum

class Outcome(str, Enum):
    EXISTING_UNIT_EXISTING_FRANCHISEE = "existing_unit_existing_franchisee"
    EXISTING_UNIT_NEW_FRANCHISEE       = "existing_unit_new_franchisee"
    NEW_UNIT_EXISTING_FRANCHISEE       = "new_unit_existing_franchisee"
    NEW_UNIT_NEW_FRANCHISEE            = "new_unit_new_franchisee"
    REVIEW                             = "review"
    HQ_EXISTING_ADDRESS                = "hq_existing_address"
    HQ_NEW_ADDRESS                     = "hq_new_address"
    # ── Partial update outcomes ───────────────────────────────────────────
    UPDATED_PHONE                      = "updated_phone"
    UPDATED_CONTACT                    = "updated_contact"
    NEW_CONTACT                        = "new_contact"
    EXISTING_CONTACT_UPDATED           = "existing_contact_updated"


class MatchPass(str, Enum):
    RAW_EXACT   = "raw_exact"     # Pass 1 — lowercase + collapse whitespace only
    NORM_EXACT  = "norm_exact"    # Pass 2 — full normalisation, exact compare
    FUZZY_NORM  = "fuzzy_norm"    # Pass 3 — rapidfuzz on normalised strings
    AI_MATCH    = "ai_match"      # Pass 4 — Claude used to decide


class FileType(str, Enum):
    unit_address   = "unit_address"
    hq_address     = "hq_address"
    partial_update = "partial_update"


class PartialUpdateSubType(str, Enum):
    phone_by_address         = "phone_by_address"         # update unit phone — match by address
    phone_by_unit_id         = "phone_by_unit_id"         # update unit phone — direct unit_id (auto-approve)
    units_for_franchisee     = "units_for_franchisee"     # new/existing units under given franchisee_id
    contact_social           = "contact_social"           # update contact social fields — global name search
    contact_by_id            = "contact_by_id"            # update contact — direct contact_id (auto-approve)
    contacts_for_franchisee  = "contacts_for_franchisee"  # add contacts to franchisee by franchisee_id
    contacts_by_company      = "contacts_by_company"      # add contacts — match by company name


class ProjectStatus(str, Enum):
    uploaded   = "uploaded"    # file saved, stats computed, not yet processed
    uploading  = "uploading"
    validating = "validating"
    processing = "processing"
    review     = "review"
    applying   = "applying"
    completed  = "completed"
    failed     = "failed"


class MatchType(str, Enum):
    exact_match = "exact_match"
    normalized_match = "normalized_match"
    fuzzy_match = "fuzzy_match"
    ai_resolved = "ai_resolved"
    need_review = "need_review"
    new_record = "new_record"
    db_only = "db_only"


class ReviewStatus(str, Enum):
    pending  = "pending"
    approved = "approved"
    rejected = "rejected"
    skipped  = "skipped"
    applied  = "applied"   # record has been written to the live prod DB
    archived = "archived"


class ContactField(str, Enum):
    ID = "ContactId"
    NAME = "ContactName"
    PHONE = "ContactPhone"
    PHONE1 = "ContactPhone1"
    PHONE2 = "ContactPhone2"
    PHONE_EXT = "ContactPhoneExt"
    EMAIL1 = "ContactEmail1"
    EMAIL2 = "ContactEmail2"
    TITLE = "ContactTitle"
    LINKEDIN = "ContactLinkedIn"
    FACEBOOK = "ContactFacebook"