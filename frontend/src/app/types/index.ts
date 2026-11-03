// ─── Enums ───────────────────────────────────────────────────────────────────

export type UserRole = "uploader" | "reviewer" | "admin";

export type FileType = "unit_address" | "hq_address" | "partial_update";

export type PartialUpdateSubType =
  | "phone_by_address"
  | "phone_by_unit_id"
  | "units_for_franchisee"
  | "contact_social"
  | "contact_by_id"
  | "contacts_for_franchisee"
  | "contacts_by_company";

export type ProjectStatus =
  | "uploaded"
  | "uploading"
  | "validating"
  | "processing"
  | "review"
  | "applying"
  | "completed"
  | "failed";

export type MatchType =
  | "exact-match"
  | "normalized-match"
  | "fuzzy-match"
  | "ai-resolved"
  | "need-review"
  | "new-record";

export type ReviewStatus = "pending" | "approved" | "rejected" | "skipped" | "applied" | "archived";

export type Outcome =
  | "existing_unit_existing_franchisee"
  | "existing_unit_new_franchisee"
  /** Frontend-only virtual outcome: existing_unit_new_franchisee WITH a MatchedFranchiseeId (transfer) */
  | "existing_unit_transfer_franchisee"
  | "new_unit_existing_franchisee"
  | "new_unit_new_franchisee"
  | "hq_existing_address"
  | "hq_new_address"
  | "updated_phone"
  | "updated_contact"
  | "new_contact"
  | "existing_contact_updated"
  | "review"
  | "db_only";

// ─── Auth ─────────────────────────────────────────────────────────────────────
// NOTE: auth.py was NOT updated — TokenResponse keeps snake_case.

export interface TokenResponse {
  access_token: string;
  token_type: string;
  role: UserRole;
  name: string;
  email: string;
}

export interface LoginRequest {
  email: string;
  password: string;
}

// ─── User ─────────────────────────────────────────────────────────────────────

export interface User {
  Id: string;
  Name: string;
  Email: string;
  Role: UserRole;
  IsActive?: boolean;
  CreatedAt?: string;
}

export interface UserCreate {
  Name: string;
  Email: string;
  Password: string;
  Role: UserRole;
}

export interface UserUpdate {
  Role?: UserRole;
  IsActive?: boolean;
}

// ─── Project ──────────────────────────────────────────────────────────────────

export interface ProjectResponse {
  Id: number;
  ProjectId: string;
  TaskId?: string | null;
  FileName: string;
  FileType: FileType;
  SubType?: string | null;
  Status: ProjectStatus;
  TotalRows: number;
  ProcessedRows: number;
  ApprovedCount: number;
  PendingCount: number;
  RejectedCount: number;
  AppliedCount: number;
  ArchivedCount?: number;
  EditedCount: number;
  NeedReview: number;
  NewRecords: number;
  // Counts are computed live from records on the backend
  ErrorMessage?: string | null;
  CreatedAt: string;
  CompletedAt?: string | null;
  totalRecords?: number | null;
}

export interface ProjectListResponse {
  Items: ProjectResponse[];
  Total: number;
}

export interface AnalyzeResponse {
  ProjectId: string;
  FileName: string;
  FileType: FileType;
  SubType?: string | null;
  SheetName?: string | null;
  Warnings?: string[];
}

// ─── Brand ────────────────────────────────────────────────────────────────────

export interface BrandResponse {
  Id: number;
  BrandName: string;
  Fruns?: number | null;
  FileType?: FileType | null;
  TotalRows: number;
  ExactMatches: number;
  NormalizedMatches: number;
  FuzzyMatches: number;
  AiResolved: number;
  NeedReview: number;
  NewRecords: number;
  ApprovedCount: number;
  PendingCount: number;
  RejectedCount: number;
  AppliedCount: number;
  EditedCount: number;
  ImportCount: number;
  ScheduledDeleteAt?: string | null;
  CreatedAt: string;
  UpdatedAt: string;
}

export interface BrandListResponse {
  Items: BrandResponse[];
  Total: number;
  Skip: number;
  Limit: number;
}

// ─── Tasks ────────────────────────────────────────────────────────────────────
// TaskProgressMeta: PascalCase from backend TaskStatusResponse.Progress

export interface TaskProgressMeta {
  Current: number;
  Total: number;
  Percent: number;
  Stage?: string | null;
}

export interface ActiveTaskResponse {
  Id: string;
  TaskType: "import" | "apply" | string;
  ProjectId?: string | null;
  BrandName?: string | null;
  FileName?: string | null;
  Status: string;
  ProgressCurrent: number;
  ProgressTotal: number;
}

export interface TaskStatusResponse {
  TaskId: string;
  Status: string;
  Progress?: TaskProgressMeta | null;
  Result?: any;
  Error?: string;
}

export interface RecordsListResponse {
  Items: RecordResponse[];
  Total: number;
  Skip: number;
  Limit: number;
}

// ─── Review ───────────────────────────────────────────────────────────────────
// MatchDetail is a raw dict produced by the matching engine (snake_case keys)

export interface MatchDetail {
  rule_slug: string;
  rule_name: string;
  match_pass: string;
  scores: Record<string, number>;
  actions: string[];
  matched_unit_id?: number | null;
  MatchedUnitId?: number | null;
  /** HQ-address import: `FranchiseeOffice.Id` when outcome is `hq_existing_address` or db_only orphan */
  matched_office_id?: number | null;
  MatchedOfficeId?: number | null;
  matched_franchisee_id?: number | null;
  MatchedFranchiseeId?: number | null;
  /** unit_address: true when the row matched a record in a different brand */
  xbrand_found?: boolean;
  /** unit_address: sorted list of brand names where the match was found */
  xbrand_brands?: string[];
  deleted_candidate_ids?: number[] | null;
  [key: string]: any;
}

// ─── Record child table typed schemas (mirrors backend record_types.py schemas) ─
// All fields are Optional — backend returns only non-null ones.

export interface Contact {
  ContactId?: number | null;
  ContactName?: string | null;
  ContactPhone1?: string | null;
  ContactPhone2?: string | null;
  ContactPhoneExt?: string | null;
  ContactEmail1?: string | null;
  ContactEmail2?: string | null;
  ContactTitle?: string | null;
  ContactLinkedIn?: string | null;
  ContactFacebook?: string | null;
  ContactHomeAddressId?: number | null;
}

export interface UnitRecordData {
  Fruns?: number | null;
  BrandName?: string | null;
  Program?: string | null;
  UnitCompanyName?: string | null;
  UnitPhone?: string | null;
  UnitPhone2?: string | null;
  UnitPhoneExt?: string | null;
  UnitEmail?: string | null;
  UnitStoreId?: string | null;
  UnitStartedDate?: string | null;
  UnitAgreementDate?: string | null;
  UnitPOS?: string | null;
  Address1?: string | null;
  Address2?: string | null;
  City?: string | null;
  State?: string | null;
  Zip?: string | null;
  HQAddress1?: string | null;
  HQAddress2?: string | null;
  HQCity?: string | null;
  HQState?: string | null;
  HQZip?: string | null;
  HQPhone1?: string | null;
  HQPhone2?: string | null;
  HQPhoneExt?: string | null;
  HQEmail?: string | null;
  HQWebsite?: string | null;
  VerifiedUnit?: number | null;
  SourceId?: string | null;
  SourceDate?: string | null;
  Contacts?: Contact[] | null;
  [key: string]: any; // allow snake_case aliases injected by normalizeRecord
}

export interface PartialRecordData {
  SubType?: string | null;
  Fruns?: number | null;
  BrandName?: string | null;
  ContactId?: number | null;
  FranchiseeId?: number | null;
  FranchiseeOfficeId?: number | null;
  FranchiseeUnitId?: number | null;
  ContactName?: string | null;
  UnitCompanyName?: string | null;
  CompanyName?: string | null;
  Address1?: string | null;
  Address2?: string | null;
  City?: string | null;
  State?: string | null;
  Zip?: string | null;
  Zip4?: string | null;
  ContactPhone1?: string | null;
  ContactPhone2?: string | null;
  ContactPhoneExt?: string | null;
  ContactEmail1?: string | null;
  ContactEmail2?: string | null;
  ContactTitle?: string | null;
  ContactLinkedIn?: string | null;
  ContactFacebook?: string | null;
  ContactHomeAddressId?: number | null;
  FranchiseePhone1?: string | null;
  FranchiseePhone2?: string | null;
  FranchiseeExt1?: string | null;
  FranchiseeEmail?: string | null;
  FranchiseeWebsite?: string | null;
  FranchiseeDescription?: string | null;
  FranchiseeLinkedIn?: string | null;
  FranchiseeFacebook?: string | null;
  FranchiseeGeneralNotes?: string | null;
  FranchiseeCompanyNotes?: string | null;
  HQAddress1?: string | null;
  HQAddress2?: string | null;
  HQCity?: string | null;
  HQState?: string | null;
  HQZip?: string | null;
  HQPhone1?: string | null;
  HQPhone2?: string | null;
  HQPhoneExt?: string | null;
  HQEmail?: string | null;
  HQWebsite?: string | null;
  UnitPhone?: string | null;
  UnitPhone2?: string | null;
  UnitPhoneExt?: string | null;
  UnitEmail?: string | null;
  UnitStartedDate?: string | null;
  UnitAgreementDate?: string | null;
  UnitPOS?: string | null;
  UnitStoreId?: string | null;
  Program?: string | null;
  VerifiedUnit?: number | null;
  SourceId?: string | null;
  SourceDate?: string | null;
  Contacts?: Contact[] | null;
  [key: string]: any;
}

export interface UnitCandidateData extends UnitRecordData {
  UnitId?: number | null;
  FranchiseeId?: number | null;
  MatchedFranchiseeId?: number | null;
  OfficeId?: number | null;
  FranchiseeCompany?: string | null;
  Zip4?: string | null;
  County?: string | null;
  MSA?: string | null;
  CBSA?: string | null;
  CandidateRank?: number | null;
  IsSelectedMatch?: number | null;
}

export interface PartialCandidateData extends PartialRecordData {
  UnitId?: number | null;
  ContactId?: number | null;
  FranchiseeId?: number | null;
  MatchedFranchiseeId?: number | null;
  CandidateRank?: number | null;
  IsSelectedMatch?: number | null;
  FranchiseeCompany?: string | null;
}

export type IncomingData = UnitRecordData | PartialRecordData;
export type CandidateData = UnitCandidateData | PartialCandidateData;



export interface RecordResponse {
  Id: number;
  ProjectId: string;
  ProjectName?: string | null;
  SubType?: string | null;
  RowNumber: number;
  MatchType: MatchType;
  Outcome?: Outcome | null;
  ConfidenceScore?: number | null;
  MatchedFranchiseeId?: number | null;
  MatchedUnitId?: number | null;
  IncomingData: IncomingData;
  ExistingData?: CandidateData[] | null;
  MatchDetail?: MatchDetail | null;
  AiReasoning?: any[] | null;
  ReviewStatus: ReviewStatus;
  ReviewedBy?: string | null;
  ReviewedAt?: string | null;
  RejectionReason?: string | null;
  EditedData?: Record<string, any> | null;
}

export interface ReviewRecordRequest {
  ReviewStatus: ReviewStatus;
  EditedData?: Record<string, any> | null;
  RejectionReason?: string | null;
  NewOutcome?: string | null;
  NewMatchedFranchiseeId?: number | null;
  SelectedCandidateUnitId?: number | null;
  DeletedCandidateIds?: number[] | null;
}


export interface ReviewQueueResponse {
  Items: RecordResponse[];
  Total: number;
  Pending: number;
  Skip: number;
  Limit: number;
}

// ─── Audit / Dashboard ────────────────────────────────────────────────────────

export interface DashboardStats {
  TotalBatches: number;
  OpenProjects: number;
  RangeFrom?: string | null;
  RangeTo?: string | null;
  RecentBatches: ProjectResponse[];
}



export interface LiveUnitContactRow {
  BrandName: string;
  Fruns: number;
  UnitEmailCount: number;
  UnitPhoneCount: number;
}

export interface MatchTypeBreakdown {
  MatchType: string;
  Count: number;
}

export interface OutcomeBreakdown {
  Outcome: string;
  Count: number;
}

export interface WeeklyThroughput {
  Week: string;
  Submitted: number;
  Approved: number;
  Rejected: number;
  Pending: number;
}

export interface HardFallbackRow {
  BrandName: string;
  FallbackCount: number;
  Total: number;
}

export interface ReportData {
  LiveUnitContacts: LiveUnitContactRow[];
  MatchTypeBreakdown: MatchTypeBreakdown[];
  OutcomeBreakdown: OutcomeBreakdown[];
  WeeklyThroughput: WeeklyThroughput[];
  HardFallbackRows: HardFallbackRow[];
  TotalBrands: number;
  TotalRecords: number;
  TotalPending: number;
  TotalApproved: number;
  TotalRejected: number;
  TotalProjects: number;
}

export interface ChangeLogResponse {
  Id: number;
  RecordId: string;
  FranchiseeId?: number | null;
  ProjectId?: string | null;
  Action: string;
  MatchType?: string | null;
  ConfidenceScore?: number | null;
  Trigger: string;
  UserEmail?: string | null;
  UserName?: string | null;
  UserRole?: string | null;
  Changes?: any[] | null;
  EditsMade: boolean;
  RejectionReason?: string | null;
  SnapshotBefore?: Record<string, any> | null;
  EntityType?: string | null;
  EntityId?: number | null;
  BrandName?: string | null;
  Fruns?: number | null;
  Timestamp: string;
}

export interface AuditLog {
  Id: number;
  RecordId?: string | null;
  ProjectId?: string | null;
  FranchiseeId?: number | null;
  UserId?: string | null;
  UserEmail?: string | null;
  UserName?: string | null;
  Action: string;
  Changes?: any[] | null;
  RejectionReason?: string | null;
  SnapshotBefore?: Record<string, any> | null;
  SnapshotAfter?: Record<string, any> | null;
  EntityType?: string | null;
  EntityId?: number | null;
  BrandName?: string | null;
  Fruns?: number | null;
  Address?: string | null;
  Timestamp: string;
  Details?: any;
}

export interface SystemLog {
  Id: number;
  Level: string;
  Service: string;
  EventType: string;
  Message: string;
  Details?: any;
  ProjectId?: number | null;
  TaskId?: string | null;
  UserId?: string | null;
  DurationMs?: number | null;
  Timestamp: string;
}

// ─── Settings ─────────────────────────────────────────────────────────────────
// SystemSetting is a frontend-normalised type (not a direct API response)

export interface SystemSetting {
  key: string;
  value: any;
  description?: string;
}
