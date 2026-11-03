import { PartialUpdateSubType } from "../../types";

export interface PartialUpdateInfo {
  label: string;
  /** What each row is matched against. */
  matchedBy: string;
  /** What gets written when a match is found. */
  updates: string;
  /** What happens to rows that do not match. */
  otherwise: string;
  /** Whether matched rows are approved without a manual review. */
  autoApproved: boolean;
}

export const PARTIAL_UPDATE_INFO: Record<PartialUpdateSubType, PartialUpdateInfo> = {
  phone_by_address: {
    label: "Update Unit Phone, match by address",
    matchedBy: "Unit address (closest address within the same ZIP).",
    updates: "Unit phone, second phone and extension.",
    otherwise: "No close address match: sent for manual review.",
    autoApproved: true,
  },
  phone_by_unit_id: {
    label: "Update Unit Phone, by Unit ID",
    matchedBy: "Unit ID (exact).",
    updates: "Unit phone, second phone and extension.",
    otherwise: "Unit ID missing or not found: sent for manual review.",
    autoApproved: true,
  },
  units_for_franchisee: {
    label: "New / Existing Units for Franchisee",
    matchedBy: "Franchisee ID, then the address among that franchisee's units.",
    updates: "Existing unit is updated, or a new unit is added under the franchisee.",
    otherwise: "Franchisee ID missing: sent for manual review.",
    autoApproved: true,
  },
  contact_social: {
    label: "Update Contact Social / Email",
    matchedBy: "Contact name (closest name across all contacts).",
    updates: "Title, phones, emails, LinkedIn and Facebook. Include at least one.",
    otherwise: "No close name match: proposed as a new contact for review.",
    autoApproved: true,
  },
  contact_by_id: {
    label: "Update Contact, by Contact ID",
    matchedBy: "Contact ID (exact).",
    updates: "Name, title, phones, emails, LinkedIn and Facebook. Include at least one.",
    otherwise: "Contact ID missing or not found: sent for manual review.",
    autoApproved: true,
  },
  contacts_for_franchisee: {
    label: "Add Contacts to Franchisee",
    matchedBy: "Franchisee ID, then contact name among that franchisee's contacts (duplicate check).",
    updates: "Adds the contact under the franchisee.",
    otherwise: "A similar name already exists: flagged as a possible duplicate. All rows are reviewed.",
    autoApproved: false,
  },
  contacts_by_company: {
    label: "Add Contacts, match by Company Name",
    matchedBy: "Franchisee by company name (exact, normalised or close match), then contact name for duplicates.",
    updates: "Adds the contact under the matched franchisee.",
    otherwise: "No franchisee found: sent for manual review. A similar contact name is flagged as a duplicate.",
    autoApproved: false,
  },
};
