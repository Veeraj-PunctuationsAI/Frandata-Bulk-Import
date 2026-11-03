/**
 * Shared constants used across BrandRecordsPage, ProjectRecordsPage,
 * ProjectsPage, ProjectCard and BrandRecordsGrid.
 * Single source of truth — import from here, never redeclare locally.
 */
export const FILE_TYPES = {
  unit_address:   "unit_address",
  hq_address:     "hq_address",
  partial_update: "partial_update",
} as const;

export const FILE_TYPE_LABEL: Record<string, string> = {
  [FILE_TYPES.unit_address]:   "Unit Address",
  [FILE_TYPES.hq_address]:     "HQ Address",
  [FILE_TYPES.partial_update]: "Partial Update",
};

export const FILE_TYPE_OPTIONS = [
  { value: FILE_TYPES.unit_address,   label: FILE_TYPE_LABEL[FILE_TYPES.unit_address] },
  { value: FILE_TYPES.hq_address,     label: FILE_TYPE_LABEL[FILE_TYPES.hq_address] },
  { value: FILE_TYPES.partial_update, label: FILE_TYPE_LABEL[FILE_TYPES.partial_update] },
];

export const MATCH_TYPES = {
  exact_match:      "exact_match",
  normalized_match: "normalized_match",
  fuzzy_match:      "fuzzy_match",
  ai_resolved:      "ai_resolved",
  need_review:      "need_review",
  new_record:       "new_record",
  db_only:          "db_only",
} as const;



export const SUB_TYPE_LABEL: Record<string, string> = {
  phone_by_address:        "Phone by Address",
  phone_by_unit_id:        "Phone by Unit ID",
  units_for_franchisee:    "Units for Franchisee",
  contact_social:          "Contact Social",
  contact_by_id:           "Contact by ID",
  contacts_for_franchisee: "Contacts for Franchisee",
  contacts_by_company:     "Contacts by Company",
};

/** Array form of SUB_TYPE_LABEL — used for sub-type filter dropdowns. */
export const PARTIAL_SUBTYPE_FILTER_OPTIONS = Object.entries(SUB_TYPE_LABEL).map(
  ([value, label]) => ({ value, label }),
);

export const STATUS_STYLE: Record<string, string> = {
  completed:  "bg-green-100 text-green-700",
  review:     "bg-amber-100 text-amber-700",
  processing: "bg-blue-100 text-blue-700",
  applying:   "bg-blue-100 text-blue-700",
  failed:     "bg-red-100 text-red-600",
  uploaded:   "bg-slate-100 text-slate-500",
  uploading:  "bg-slate-100 text-slate-500",
  validating: "bg-slate-100 text-slate-500",
};

export const REVIEW_FILTER_OPTIONS = [
  { value: "all",       label: "Statuses" },
  { value: "pending",   label: "Pending" },
  { value: "approved",  label: "Approved" },
  { value: "applied",   label: "Applied" },
  { value: "archived",  label: "Archived" },
  { value: "rejected",  label: "Rejected" },
];

export const MATCH_FILTER_OPTIONS = [
  { value: "all",               label: "All Match Types" },
  { value: MATCH_TYPES.exact_match,       label: "Exact Match" },
  { value: MATCH_TYPES.normalized_match,  label: "Normalized Match" },
  { value: MATCH_TYPES.fuzzy_match,       label: "Fuzzy Match" },
  { value: MATCH_TYPES.ai_resolved,       label: "AI Resolved" },
  { value: MATCH_TYPES.need_review,       label: "Needs Review" },
  { value: MATCH_TYPES.new_record,        label: "New Record" },
];

export const MATCH_TYPE_APPLY_OPTIONS = [
  { value: MATCH_TYPES.exact_match,       label: "Exact Match" },
  { value: MATCH_TYPES.normalized_match,  label: "Normalized Match" },
  { value: MATCH_TYPES.fuzzy_match,       label: "Fuzzy Match" },
  { value: MATCH_TYPES.ai_resolved,       label: "AI Resolved" },
];

export const OUTCOMES = {
  existing_unit_existing_franchisee:  "existing_unit_existing_franchisee",
  existing_unit_new_franchisee:       "existing_unit_new_franchisee",
  /** Frontend-only virtual outcome: existing_unit_new_franchisee WITH MatchedFranchiseeId */
  existing_unit_transfer_franchisee:  "existing_unit_transfer_franchisee",
  new_unit_existing_franchisee:       "new_unit_existing_franchisee",
  new_unit_new_franchisee:            "new_unit_new_franchisee",
  hq_existing_address:                "hq_existing_address",
  hq_new_address:                     "hq_new_address",
  updated_phone:                      "updated_phone",
  updated_contact:                    "updated_contact",
  new_contact:                        "new_contact",
  existing_contact_updated:           "existing_contact_updated",
  review:                             "review",
  db_only:                            "db_only",
} as const;

/**
 * Single source of truth for all outcome values.
 * `label`     — display text used in both the AG Grid cell renderer and dropdown filters.
 * `color`     — CSS variable for grid cell colouring.
 * `fileTypes` — which file-type dropdowns this outcome appears in.
 */
const OUTCOME_META: Record<keyof typeof OUTCOMES, {
  label: string;
  color: string;
  fileTypes: string[];
}> = {
  // unit-address
  [OUTCOMES.existing_unit_existing_franchisee]:  { label: "Existing Unit – Existing Franchisee",  color: "var(--accent-foreground)", fileTypes: [FILE_TYPES.unit_address] },
  [OUTCOMES.existing_unit_new_franchisee]:        { label: "Existing Unit – New Franchisee",        color: "var(--accent-foreground)", fileTypes: [FILE_TYPES.unit_address] },
  [OUTCOMES.existing_unit_transfer_franchisee]:   { label: "Existing Unit – Transfer Franchisee",   color: "var(--accent-foreground)", fileTypes: [FILE_TYPES.unit_address] },
  [OUTCOMES.new_unit_existing_franchisee]:        { label: "New Unit – Existing Franchisee",        color: "var(--accent-foreground)", fileTypes: [FILE_TYPES.unit_address] },
  [OUTCOMES.new_unit_new_franchisee]:             { label: "New Unit – New Franchisee",             color: "var(--primary)",           fileTypes: [FILE_TYPES.unit_address] },
  // hq-address
  [OUTCOMES.hq_existing_address]: { label: "HQ – Existing Address", color: "var(--accent-foreground)", fileTypes: [FILE_TYPES.hq_address] },
  [OUTCOMES.hq_new_address]:      { label: "HQ – New Address",      color: "var(--primary)",            fileTypes: [FILE_TYPES.hq_address] },
  // partial-update
  [OUTCOMES.updated_phone]:            { label: "Update Phone",            color: "var(--accent-foreground)", fileTypes: [FILE_TYPES.partial_update] },
  [OUTCOMES.updated_contact]:          { label: "Update Contact",          color: "var(--accent-foreground)", fileTypes: [FILE_TYPES.partial_update] },
  [OUTCOMES.new_contact]:              { label: "New Contact",              color: "var(--primary)",            fileTypes: [FILE_TYPES.partial_update] },
  [OUTCOMES.existing_contact_updated]: { label: "Update Existing Contact", color: "var(--accent-foreground)", fileTypes: [FILE_TYPES.partial_update] },
  // shared
  [OUTCOMES.review]:  { label: "Needs Review",          color: "var(--muted-foreground)", fileTypes: [FILE_TYPES.unit_address, FILE_TYPES.hq_address, FILE_TYPES.partial_update] },
  [OUTCOMES.db_only]: { label: "Not In File (DB Only)", color: "var(--destructive)",      fileTypes: [FILE_TYPES.unit_address, FILE_TYPES.hq_address] },
};

/** Outcome display metadata used by the AG Grid cell renderer. Derived from OUTCOME_META. */
export const OUTCOME_LABEL: Record<string, { label: string; color: string }> =
  Object.fromEntries(Object.entries(OUTCOME_META).map(([k, v]) => [k, { label: v.label, color: v.color }]));

/** Outcome filter options keyed by file type. Derived from OUTCOME_META. */
export const OUTCOME_FILTER_OPTIONS: Record<string, { value: string; label: string }[]> =
  Object.fromEntries(
    ([FILE_TYPES.unit_address, FILE_TYPES.hq_address, FILE_TYPES.partial_update] as const).map((ft) => [
      ft,
      [
        { value: "all", label: "All Outcomes" },
        ...Object.entries(OUTCOME_META)
          .filter(([value, v]) => v.fileTypes.includes(ft) && value !== OUTCOMES.db_only)
          .map(([value, v]) => ({ value, label: v.label })),
      ],
    ]),
  );

export const db_only = { label: "Not In File (DB Only)", color: "var(--destructive)",      fileTypes: [FILE_TYPES.unit_address, FILE_TYPES.hq_address] };

export const REVIEW_OPTIONS = [
  "pending",
  "approved",
  "rejected",
  "skipped",
] as const;

export const STATUS_COLOR: Record<string, string> = {
  approved:  "var(--primary)",
  applied:   "#059669",
  archived:  "#a855f7",
  completed: "#10b981",
  rejected:  "var(--destructive)",
  pending:   "var(--muted-foreground)",
  skipped:   "var(--muted-foreground)",
};

/** Search field options keyed by file type. */
export const SEARCH_FIELDS_BY_FILE_TYPE: Record<string, { value: string; label: string }[]> = {
  [FILE_TYPES.unit_address]: [
    { value: "company_name", label: "Company Name" },
    { value: "address",      label: "Address" },
    { value: "contact_name", label: "Contact Name" },
  ],
  [FILE_TYPES.hq_address]: [
    { value: "company_name", label: "Company Name" },
    { value: "address",      label: "HQ Address" },
    { value: "contact_name", label: "Contact Name" },
  ],
  [FILE_TYPES.partial_update]: [
    { value: "company_name", label: "Company Name" },
    { value: "contact_name", label: "Contact Name" },
  ],
};

/** Search field options for partial-update sub-types (overrides the file-type default). */
export const SEARCH_FIELDS_BY_SUB_TYPE: Record<string, { value: string; label: string }[]> = {
  phone_by_address:        [{ value: "brand_name", label: "Brand Name" }, { value: "address", label: "Address" }],
  phone_by_unit_id:        [{ value: "brand_name", label: "Brand Name" }, { value: "address", label: "Address" }],
  units_for_franchisee:    [{ value: "company_name", label: "Company Name" }, { value: "address", label: "Address" }],
  contact_social:          [{ value: "contact_name", label: "Contact Name" }, { value: "company_name", label: "Company Name" }],
  contact_by_id:           [{ value: "contact_name", label: "Contact Name" }, { value: "company_name", label: "Company Name" }],
  contacts_for_franchisee: [{ value: "contact_name", label: "Contact Name" }, { value: "company_name", label: "Company Name" }],
  contacts_by_company:     [{ value: "company_name", label: "Company Name" }, { value: "contact_name", label: "Contact Name" }],
};
