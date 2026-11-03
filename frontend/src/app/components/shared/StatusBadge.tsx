import { Badge } from "../ui/badge";
import { ProjectStatus, ReviewStatus, Outcome } from "../../types";
import { OUTCOMES } from "../../constants/records";

export const PROJECT_STATUS_META: Record<ProjectStatus, { label: string; cls: string }> = {
  uploaded:    { label: "Uploaded",     cls: "bg-muted text-foreground hover:bg-muted" },
  completed:  { label: "Completed",    cls: "bg-green-100 text-green-700 hover:bg-green-100" },
  review:     { label: "Needs Review", cls: "bg-yellow-100 text-yellow-700 hover:bg-yellow-100" },
  failed:     { label: "Failed",       cls: "bg-red-100 text-red-700 hover:bg-red-100" },
  processing: { label: "Processing",   cls: "bg-blue-100 text-blue-700 hover:bg-blue-100" },
  uploading:  { label: "Uploading",    cls: "bg-muted text-foreground hover:bg-muted" },
  validating: { label: "Validating",   cls: "bg-purple-100 text-purple-700 hover:bg-purple-100" },
  applying:   { label: "Applying",     cls: "bg-orange-100 text-orange-700 hover:bg-orange-100" },
};

export const MATCH_TYPE_META: Record<string, { label: string; cls: string }> = {
  "exact-match":      { label: "Exact Match",      cls: "bg-green-100 text-green-700" },
  "normalized-match": { label: "Normalized Match",  cls: "bg-green-100 text-green-700" },
  "fuzzy-match":      { label: "Fuzzy Match",       cls: "bg-yellow-100 text-yellow-700" },
  "ai-resolved":      { label: "AI Resolved",       cls: "bg-blue-100 text-blue-700" },
  "need-review":      { label: "Need Review",       cls: "bg-red-100 text-red-700" },
  "new-record":       { label: "New Record",        cls: "bg-purple-100 text-purple-700" },
};

export const REVIEW_STATUS_META: Record<ReviewStatus, { label: string; cls: string }> = {
  pending:  { label: "Pending",  cls: "bg-muted text-muted-foreground" },
  approved: { label: "Approved", cls: "bg-green-100 text-green-700" },
  rejected: { label: "Rejected", cls: "bg-red-100 text-red-700" },
  skipped:  { label: "Skipped",  cls: "bg-muted text-muted-foreground" },
  applied:  { label: "Applied",  cls: "bg-blue-100 text-blue-700" },
  archived: { label: "Archived", cls: "bg-purple-100 text-purple-700" },
};

export const OUTCOME_META: Record<Outcome, { label: string; cls: string }> = {
  [OUTCOMES.existing_unit_existing_franchisee]:  { label: "Existing Unit / Franchisee",         cls: "bg-green-100 text-green-700" },
  [OUTCOMES.existing_unit_new_franchisee]:        { label: "Existing Unit – New Franchisee",      cls: "bg-blue-100 text-blue-700" },
  [OUTCOMES.existing_unit_transfer_franchisee]:   { label: "Existing Unit – Transfer Franchisee", cls: "bg-cyan-100 text-cyan-700" },
  [OUTCOMES.new_unit_existing_franchisee]:        { label: "New Unit / Existing Franchisee",     cls: "bg-purple-100 text-purple-700" },
  [OUTCOMES.new_unit_new_franchisee]:             { label: "New Unit / New Franchisee",          cls: "bg-indigo-100 text-indigo-700" },
  [OUTCOMES.hq_existing_address]:               { label: "HQ – Existing Address",       cls: "bg-green-100 text-green-700" },
  [OUTCOMES.hq_new_address]:                    { label: "HQ – New Address",            cls: "bg-indigo-100 text-indigo-700" },
  [OUTCOMES.updated_phone]:                     { label: "Phone Updated",               cls: "bg-green-100 text-green-700" },
  [OUTCOMES.updated_contact]:                   { label: "Contact Updated",             cls: "bg-blue-100 text-blue-700" },
  [OUTCOMES.new_contact]:                       { label: "New Contact",                 cls: "bg-purple-100 text-purple-700" },
  [OUTCOMES.existing_contact_updated]:          { label: "Existing Contact Updated",    cls: "bg-blue-100 text-blue-700" },
  [OUTCOMES.review]:                            { label: "Needs Review",                cls: "bg-orange-100 text-orange-700" },
  [OUTCOMES.db_only]:                           { label: "DB Only",                     cls: "bg-muted text-foreground" },
};

export function ProjectStatusBadge({ status }: { status: ProjectStatus }) {
  const meta = PROJECT_STATUS_META[status] ?? { label: status, cls: "bg-muted text-foreground" };
  return <Badge className={meta.cls}>{meta.label}</Badge>;
}

export function MatchTypeBadge({ type }: { type: string }) {
  const meta = MATCH_TYPE_META[type] ?? { label: type, cls: "bg-muted text-foreground" };
  return <Badge className={meta.cls}>{meta.label}</Badge>;
}

export function ReviewStatusBadge({ status }: { status: ReviewStatus }) {
  const meta = REVIEW_STATUS_META[status] ?? { label: status, cls: "bg-muted text-foreground" };
  return <Badge className={meta.cls}>{meta.label}</Badge>;
}

export function OutcomeBadge({ outcome }: { outcome: Outcome | null | undefined }) {
  if (!outcome) return <span className="text-muted-foreground text-xs">—</span>;
  const meta = OUTCOME_META[outcome] ?? { label: outcome, cls: "bg-muted text-foreground" };
  return <Badge className={`${meta.cls} text-xs whitespace-nowrap`}>{meta.label}</Badge>;
}
