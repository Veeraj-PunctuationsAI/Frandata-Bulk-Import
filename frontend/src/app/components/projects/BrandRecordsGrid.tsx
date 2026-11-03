import { useCallback, useMemo, useRef, useState, useEffect, forwardRef } from "react";
import { AgGridReact } from "ag-grid-react";
import {
  ColDef,
  CellValueChangedEvent,
  GetRowIdParams,
  GridReadyEvent,
  ModuleRegistry,
  AllCommunityModule,
  themeQuartz,
  RowClassParams,
  SortChangedEvent,
  SelectionChangedEvent,
} from "ag-grid-community";
import { Button } from "../ui/button";
import { Loader2, Save, RotateCcw, AlertCircle, Columns2, Search, Upload, TriangleAlert, Trash, CheckCircle2, Database } from "lucide-react";
import { Switch } from "../ui/switch";
import { toast } from "sonner";
import { ContactEditorModal } from "./ContactEditorModal";
import { RecordResponse, ReviewRecordRequest } from "../../types";
import { reviewService } from "../../services/reviewService";
import { importService } from "../../services/importService";
import { useUIStore, loadUserPreferencesFromBackend } from "../../store/uiStore";
import { UNIT_ADDRESS_COLS, HQ_ADDRESS_COLS, BRAND_COLS, PARTIAL_UPDATE_COLS, PARTIAL_SUBTYPE_COLS, type ColConfig } from './ColsConst';
import { MATCH_FILTER_OPTIONS, OUTCOME_FILTER_OPTIONS, OUTCOME_LABEL, OUTCOMES, FILE_TYPES } from '../../constants/records';
import { REVIEW_OPTIONS, STATUS_COLOR, FranchiseeIdCell, OutcomeCell, MatchInfoCell, CandidateUnitRadioCell, CandidateFranchiseeRadioCell, StatusCell, MarkDeleteCell, ScoreCell, SCORE_LABEL_MAP, closeMatchInfoPopover, resolveFrontendOutcome, type RowData } from './RecordCellRenderers';

ModuleRegistry.registerModules([AllCommunityModule]);

// Remove AG Grid's built-in rounded wrapper border so the outer container controls the shape
// Hover / checked-row overlays come from the shared highlight palette in styles/theme.css
const customTheme = themeQuartz.withParams({
  wrapperBorderRadius: 0,
  wrapperBorder: false,
  rowHoverColor: "var(--hl-hover)",
  selectedRowBackgroundColor: "var(--hl-selected)",
});

interface PendingChange {
  recordId: number; field: string; oldValue: unknown; newValue: unknown;
}

export interface BrandRecordsGridRef {
  toggleColumnPanel: () => void;
  toggleMaximize: () => void;
}

interface Props {
  records: RecordResponse[];
  loading: boolean;
  total: number;
  page: number;
  totalPages: number;
  onPageChange: (page: number) => void;
  onRecordsUpdated?: (updatedRecords?: RecordResponse[], deletedIds?: number[]) => void;
  onUnsavedChangesChange?: (hasChanges: boolean) => void;
  fileType?: string;
  subType?: string;
  projectId?: string;
  brandName?: string;
  sortField?: string | null;
  sortDir?: "asc" | "desc" | null;
  onSortRequested?: (sort_by: string | null, sort_dir: "asc" | "desc" | null) => void;
  excludeApproved: boolean;
  onExcludeApprovedChange: (checked: boolean) => void;
  excludeApplied: boolean;
  onExcludeAppliedChange: (checked: boolean) => void;
  dbOnly: boolean;
  onDbOnlyChange: (checked: boolean) => void;
  hasPendingRecords?: boolean;
  hideDbOnly?: boolean;
}

// Custom Skeleton Component for our loading rows
const SkeletonCell = () => (
  <div className="flex items-center w-full h-full py-1.5">
    <div className="h-3.5 w-full bg-slate-200 animate-pulse rounded-sm"></div>
  </div>
);

const CONTACT_FIELDS = [
  "ContactName",
  "ContactPhone",
  "ContactPhone1",
  "ContactPhone2",
  "ContactPhoneExt",
  "ContactEmail1",
  "ContactEmail2",
  "ContactTitle",
  "ContactLinkedIn",
  "ContactFacebook"
];

const getRecordContacts = (r: RecordResponse, recordChanges?: PendingChange[]): any[] => {
  const contactsChange = recordChanges?.find(c => c.field === "Contacts" || c.field === "contacts");
  if (contactsChange && Array.isArray(contactsChange.newValue)) {
    return contactsChange.newValue;
  }
  const editContacts = r.EditedData?.Contacts || r.EditedData?.contacts;
  if (editContacts && Array.isArray(editContacts)) {
    return editContacts;
  }
  const incContacts = r.IncomingData?.Contacts;
  if (incContacts && Array.isArray(incContacts)) {
    return incContacts;
  }
  return [];
};

// Contact order is decided by the backend (best match first); do not re-sort here.
const getJoinedContactFieldValue = (contacts: any[], field: string, _incomingRecord?: RecordResponse): string => {
  if (!Array.isArray(contacts) || contacts.length === 0) return "";

  const normField = field.toLowerCase().replace(/_/g, "");
  let keys = [field];
  if (normField === "contactphone" || normField === "contactphone1") {
    keys = ["ContactPhone1", "ContactPhone", "contact_phone1", "contact_phone"];
  } else if (normField === "contactemail" || normField === "contactemail1") {
    keys = ["ContactEmail1", "ContactEmail", "contact_email1", "contact_email"];
  }

  const values: string[] = [];
  contacts.forEach(c => {
    if (!c) return;
    if (typeof c === "string") {
      if (normField === "contactname") values.push(c.trim());
      return;
    }
    const foundKey = keys.find(k => k in c) || Object.keys(c).find(k => k.toLowerCase().replace(/_/g, "") === normField);
    const val = foundKey ? c[foundKey] : undefined;
    if (val != null && String(val).trim() !== "") {
      values.push(String(val).trim());
    }
  });

  return Array.from(new Set(values)).join(" / ");
};

/** Legend chip for a row highlight: same fill + left bar the grid row uses. */
const HlSwatch = ({ bg, bar }: { bg: string; bar: string }) => (
  <span
    className="inline-block h-3 w-4 rounded-sm shrink-0"
    style={{ background: bg, boxShadow: `inset 3px 0 0 ${bar}`, border: "1px solid color-mix(in srgb, currentColor 15%, transparent)" }}
  />
);

const GRID_KEY = "brand_records_grid";

const BrandRecordsGrid = forwardRef<BrandRecordsGridRef, Props>(function BrandRecordsGrid({
  records, loading, total, page, totalPages, onPageChange,
  onRecordsUpdated, onUnsavedChangesChange, fileType, subType,
  projectId, brandName, sortField, sortDir, onSortRequested,
  excludeApproved, onExcludeApprovedChange, excludeApplied, onExcludeAppliedChange, dbOnly, onDbOnlyChange, hasPendingRecords, hideDbOnly
}, ref) {
  const gridRef = useRef<AgGridReact<RowData>>(null);
  const resizeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [changes, setChanges] = useState<Map<number, PendingChange[]>>(new Map());
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [showColPanel, setShowColPanel] = useState(false);
  const [hiddenCols, setHiddenCols] = useState<Set<string>>(() => {
    try {
      const persisted = useUIStore.getState().hiddenColumns?.[GRID_KEY];
      if (persisted) {
        return new Set(persisted);
      }
    } catch { }
    return new Set(["_scoreAddr", "_scoreContact", "_scoreCompany", "_scoreContactFranchisee", "_scoreCompanyFranchisee"]);
  });
  const colPanelRef = useRef<HTMLDivElement | null>(null);
  const [colSearch, setColSearch] = useState("");

  const [selectedUnitMap, setSelectedUnitMap] = useState<Map<number, number>>(new Map());
  const [selectedFranchiseeMap, setSelectedFranchiseeMap] = useState<Map<number, number>>(new Map());
  const [deletedCandidatesMap, setDeletedCandidatesMap] = useState<Map<number, Set<number>>>(new Map());
  const outcomeOverrideRef = useRef<Map<number, string>>(new Map());

  const [selectedRowIds, setSelectedRowIds] = useState<Set<number>>(new Set());
  const [selectedDbOnlyIds, setSelectedDbOnlyIds] = useState<Set<number>>(new Set());
  const [bulkOutcome, setBulkOutcome] = useState<string>("");
  const [bulkStatus, setBulkStatus] = useState<string>("");
  const [gridKey, setGridKey] = useState(0);
  const [applyingSelected, setApplyingSelected] = useState(false);
  const [applySelectedConfirmOpen, setApplySelectedConfirmOpen] = useState(false);
  const [applySelectedFinalConfirmOpen, setApplySelectedFinalConfirmOpen] = useState(false);
  const [approvedIdsToApply, setApprovedIdsToApply] = useState<number[]>([]);
  const [deleteDbConfirmOpen, setDeleteDbConfirmOpen] = useState(false);
  const [deletingDb, setDeletingDb] = useState(false);

  // DB Only Single Candidate Delete Modal State
  const [dbOnlyDeleteCandidate, setDbOnlyDeleteCandidate] = useState<{ recordId: number; candidateId: number } | null>(null);
  const [deletingCandidate, setDeletingCandidate] = useState(false);

  // DB Only Toggle Warning Modal
  const [dbOnlyWarningOpen, setDbOnlyWarningOpen] = useState(false);

  // Contact Modal State
  const [contactsModalOpen, setContactsModalOpen] = useState(false);
  const [activeRecordId, setActiveRecordId] = useState<number | null>(null);
  const [modalContacts, setModalContacts] = useState<any[]>([]);

  const handleOpenContactsModal = useCallback((recordId: number) => {
    const record = records.find(r => r.Id === recordId);
    if (!record) return;

    const resolved = getRecordContacts(record, changes.get(recordId));
    setActiveRecordId(recordId);
    setModalContacts(resolved);
    setContactsModalOpen(true);
  }, [records, changes]);

  const handleSaveChangesInModal = useCallback((cleanedContacts: any[]) => {
    if (activeRecordId === null) return;

    const record = records.find(r => r.Id === activeRecordId);
    const joinedNames = getJoinedContactFieldValue(cleanedContacts, "contact_name", record);

    setChanges((prev) => {
      const next = new Map(prev);

      // Filter out existing changes for contact fields and "contacts"
      let list = (next.get(activeRecordId) ?? []).filter(
        (c) => c.field !== "contacts" && !CONTACT_FIELDS.includes(c.field)
      );

      // Add "contacts" list of dicts change
      list.push({ recordId: activeRecordId, field: "contacts", oldValue: null, newValue: cleanedContacts });

      // Add "contact_name" change (display field)
      list.push({ recordId: activeRecordId, field: "contact_name", oldValue: null, newValue: joinedNames });

      next.set(activeRecordId, list);
      return next;
    });

    const rowNode = gridRef.current?.api?.getRowNode(`${activeRecordId}_inc`);
    if (rowNode) {
      rowNode.setDataValue("_dirty", true);
      rowNode.setDataValue("contact_name", joinedNames);

      // Update other contact cell values visually in Ag-Grid using joined values
      CONTACT_FIELDS.forEach(field => {
        if (field !== "contact_name") {
          const joinedVal = getJoinedContactFieldValue(cleanedContacts, field, record);
          rowNode.setDataValue(field, joinedVal);
        }
      });
    }

    gridRef.current?.api?.redrawRows();
    setContactsModalOpen(false);
  }, [activeRecordId, records]);

  const onSelectionChanged = useCallback((e: SelectionChangedEvent<RowData>) => {
    const ids = new Set<number>();
    const dbOnlyIds = new Set<number>();
    e.api.getSelectedRows().forEach((r) => {
      if (r._isIncoming) ids.add(r._id);
      if (r._isDbOnly) dbOnlyIds.add(r._id);
    });
    setSelectedRowIds(ids);
    setSelectedDbOnlyIds(dbOnlyIds);
  }, []);

  const selectedApprovedCount = useMemo(() => {
    let count = 0;
    selectedRowIds.forEach((id) => {
      const rec = records.find((r) => r.Id === id);
      if (rec && rec.ReviewStatus === "approved") {
        count++;
      }
    });
    return count;
  }, [selectedRowIds, records]);

  const handleApplySelectedClick = useCallback(() => {
    if (changes.size > 0) {
      toast.error("You have unsaved changes. Please save or discard them first.");
      return;
    }
    const approvedIds: number[] = [];
    selectedRowIds.forEach((id) => {
      const rec = records.find((r) => r.Id === id);
      if (rec && rec.ReviewStatus === "approved") {
        approvedIds.push(id);
      }
    });

    if (approvedIds.length === 0) {
      toast.error("Please select at least one approved record to apply.");
      return;
    }

    setApprovedIdsToApply(approvedIds);
    setApplySelectedConfirmOpen(true);
  }, [changes.size, selectedRowIds, records]);

  const handleApplySelectedConfirm = useCallback(async () => {
    setApplySelectedConfirmOpen(false);
    setApplyingSelected(true);
    try {
      let res;
      if (projectId) {
        res = await importService.applyProject(projectId, { RecordIds: approvedIdsToApply }, true);
      } else if (brandName) {
        res = await importService.applyBrand(brandName, fileType, { RecordIds: approvedIdsToApply }, true);
      } else {
        throw new Error("No Project ID or Brand Name provided to apply records.");
      }

      const summary = res.Summary ?? {};
      const inserted = summary.inserted ?? 0;
      const updated = summary.updated ?? 0;
      const rejected = (summary.rejected ?? 0) + (summary.errors ?? 0);
      const label = brandName ?? projectId ?? "Records";
      toast.custom(() => (
        <div className="w-80 rounded-xl border border-green-200 shadow-xl bg-white p-4">
          <div className="flex items-start gap-3">
            <div className="mt-0.5 shrink-0 text-green-500">
              <CheckCircle2 className="size-5" />
            </div>
            <div className="flex-1 min-w-0">
              <p className="text-sm font-semibold text-gray-900">Apply complete</p>
              <p className="text-xs text-gray-500 truncate mt-0.5">
                <Database className="size-3 inline mr-1" />{label}
              </p>
            </div>
          </div>
          <div className="mt-3 grid grid-cols-3 gap-1 text-center">
            <div className="rounded-md bg-green-50 border border-green-100 px-1 py-1.5">
              <p className="text-sm font-bold text-green-700">{inserted.toLocaleString()}</p>
              <p className="text-[10px] text-green-600 mt-0.5">Inserted</p>
            </div>
            <div className="rounded-md bg-blue-50 border border-blue-100 px-1 py-1.5">
              <p className="text-sm font-bold text-blue-700">{updated.toLocaleString()}</p>
              <p className="text-[10px] text-blue-600 mt-0.5">Updated</p>
            </div>
            <div className="rounded-md bg-red-50 border border-red-100 px-1 py-1.5">
              <p className="text-sm font-bold text-red-700">{rejected.toLocaleString()}</p>
              <p className="text-[10px] text-red-600 mt-0.5">Rejected</p>
            </div>
          </div>
        </div>
      ), { duration: 6000 });
      gridRef.current?.api?.deselectAll();
      if (onRecordsUpdated) {
        try {
          const appliedRecords = await Promise.all(
            approvedIdsToApply.map((id) => reviewService.getRecord(id))
          );
          onRecordsUpdated(appliedRecords);
        } catch (fetchErr) {
          const appliedRecords = approvedIdsToApply.map(id => {
            const rec = records.find(r => r.Id === id);
            if (rec) {
              return {
                ...rec,
                ReviewStatus: "applied" as any,
              };
            }
            return null;
          }).filter(Boolean) as RecordResponse[];
          onRecordsUpdated(appliedRecords);
        }
      }
    } catch (err: any) {
      const d = err?.response?.data?.detail;
      toast.error(typeof d === "string" ? d : "Failed to apply selected records.");
    } finally {
      setApplyingSelected(false);
    }
  }, [approvedIdsToApply, projectId, brandName, fileType, onRecordsUpdated, records]);

  // Init / reset candidate selection and deletions when records change
  useEffect(() => {
    const unitMap = new Map<number, number>();
    const franMap = new Map<number, number>();
    const delMap = new Map<number, Set<number>>();
    outcomeOverrideRef.current.clear();
    records.forEach((r) => {
      const dbItems = Array.isArray(r.ExistingData) ? r.ExistingData : [];
      const matchedUnitId = r.MatchDetail?.matched_unit_id;
      const matchedFrId = r.MatchedFranchiseeId ?? r.MatchDetail?.matched_franchisee_id;

      if (matchedUnitId != null && dbItems.length > 0) {
        const idx = dbItems.findIndex((db) => db.UnitId === matchedUnitId);
        if (idx !== -1) {
          unitMap.set(r.Id, idx);
        }
      }
      if (dbItems.length >= 1 && !unitMap.has(r.Id)) {
        if (r.Outcome === OUTCOMES.existing_unit_existing_franchisee || r.Outcome === OUTCOMES.existing_unit_new_franchisee) {
          const firstUnitIdx = dbItems.findIndex((db) => db.UnitId != null);
          unitMap.set(r.Id, firstUnitIdx !== -1 ? firstUnitIdx : 0);
        }
      }

      if (matchedFrId != null && dbItems.length > 0) {
        const idx = dbItems.findIndex((db) => db.FranchiseeId === matchedFrId);
        if (idx !== -1) {
          franMap.set(r.Id, idx);
        }
      }
      if (dbItems.length >= 1 && !franMap.has(r.Id)) {
        if (r.Outcome === OUTCOMES.existing_unit_existing_franchisee || r.Outcome === OUTCOMES.new_unit_existing_franchisee) {
          franMap.set(r.Id, 0);
        }
        if (r.Outcome === OUTCOMES.existing_unit_new_franchisee && r.MatchedFranchiseeId != null) {
          const idx = dbItems.findIndex((db) => db.FranchiseeId === r.MatchedFranchiseeId);
          franMap.set(r.Id, idx !== -1 ? idx : 0);
        }
      }

      // Initialize deleted candidate IDs from MatchDetail
      const savedDeleted = r.MatchDetail?.deleted_candidate_ids;
      if (Array.isArray(savedDeleted) && savedDeleted.length > 0) {
        delMap.set(r.Id, new Set(savedDeleted.map(id => Number(id))));
      }
    });
    setSelectedUnitMap(unitMap);
    setSelectedFranchiseeMap(franMap);
    setDeletedCandidatesMap(delMap);
  }, [records]);

  // Redraw grid rows when selections/deletions change so style/class updates are applied instantly
  useEffect(() => {
    if (gridRef.current?.api) {
      gridRef.current.api.redrawRows();
    }
  }, [deletedCandidatesMap, selectedUnitMap, selectedFranchiseeMap]);

  const onSelectUnit = useCallback((recordId: number, dbIndex: number) => {
    setSelectedUnitMap((prev) => {
      const next = new Map(prev);
      next.set(recordId, dbIndex);
      return next;
    });

    setSelectedFranchiseeMap((prev) => {
      const next = new Map(prev);
      next.set(recordId, dbIndex);
      return next;
    });

    setChanges((prev) => {
      const next = new Map(prev);
      const list = (next.get(recordId) ?? []).filter((c) => c.field !== "_selectUnit" && c.field !== "_selectFranchisee");
      list.push({ recordId, field: "_selectUnit", oldValue: null, newValue: dbIndex });
      list.push({ recordId, field: "_selectFranchisee", oldValue: null, newValue: dbIndex });
      next.set(recordId, list);
      return next;
    });

    const rowNode = gridRef.current?.api?.getRowNode(`${recordId}_inc`);
    if (rowNode) {
      rowNode.setDataValue("_dirty", true);
    }
    gridRef.current?.api?.redrawRows();
  }, []);

  const onSelectFranchisee = useCallback((recordId: number, dbIndex: number) => {
    setSelectedFranchiseeMap((prev) => {
      const next = new Map(prev);
      next.set(recordId, dbIndex);
      return next;
    });

    setChanges((prev) => {
      const next = new Map(prev);
      const list = (next.get(recordId) ?? []).filter((c) => c.field !== "_selectFranchisee");
      list.push({ recordId, field: "_selectFranchisee", oldValue: null, newValue: dbIndex });
      next.set(recordId, list);
      return next;
    });

    const rowNode = gridRef.current?.api?.getRowNode(`${recordId}_inc`);
    if (rowNode) {
      rowNode.setDataValue("_dirty", true);
    }
    gridRef.current?.api?.redrawRows();
  }, []);

  const onToggleMarkDelete = useCallback((recordId: number, candidateId: number, isDbOnly?: boolean) => {
    if (isDbOnly) {
      setDbOnlyDeleteCandidate({ recordId, candidateId });
      return;
    }
    let isNowChecked = false;
    setDeletedCandidatesMap((prev) => {
      const next = new Map(prev);
      const set = new Set(next.get(recordId) ?? []);
      if (set.has(candidateId)) {
        set.delete(candidateId);
        isNowChecked = false;
      } else {
        set.add(candidateId);
        isNowChecked = true;
      }
      if (set.size === 0) {
        next.delete(recordId);
      } else {
        next.set(recordId, set);
      }
      return next;
    });

    setChanges((prev) => {
      const next = new Map(prev);
      const list = (next.get(recordId) ?? []).filter((c) => c.field !== "_deletedCandidates");
      list.push({ recordId, field: "_deletedCandidates", oldValue: null, newValue: Date.now() });
      // For db_only rows, also record the status change driven by the checkbox
      if (isDbOnly) {
        const newStatus = isNowChecked ? "approved" : "pending";
        const filtered = list.filter((c) => c.field !== "_reviewStatus");
        filtered.push({ recordId, field: "_reviewStatus", oldValue: null, newValue: newStatus });
        next.set(recordId, filtered);
        return next;
      }
      next.set(recordId, list);
      return next;
    });

    // For db_only rows: sync the status cell value in the grid
    if (isDbOnly) {
      const newStatus = isNowChecked ? "approved" : "pending";
      const rowNode = gridRef.current?.api?.getRowNode(`${recordId}_db_0`);
      if (rowNode) rowNode.setDataValue("_reviewStatus", newStatus);
    }

    const rowNode = gridRef.current?.api?.getRowNode(`${recordId}_inc`);
    if (rowNode) {
      rowNode.setDataValue("_dirty", true);
    }
    gridRef.current?.api?.redrawRows();
  }, []);

  const setHiddenColumnsPersist = useUIStore((s) => s.setHiddenColumns);
  const setColumnStatePersist = useUIStore((s) => s.setColumnState);
  const activeSubType = fileType === FILE_TYPES.partial_update ? subType : undefined;
  // Key column positions by view scope (project vs brand) and file-type so each view has an independent layout
  const colStateKey = `col_pos_${projectId ? "project" : "brand"}_${fileType ?? "unit_address"}${activeSubType ? `_${activeSubType}` : ""}`;
  const isApplyingStateRef = useRef(false);

  const applySavedColumnState = useCallback(() => {
    const api = gridRef.current?.api;
    if (!api) return;
    try {
      const savedColState: any[] | undefined = useUIStore.getState().columnState?.[colStateKey];
      if (savedColState && savedColState.length > 0) {
        isApplyingStateRef.current = true;
        // Strip transient 'sort' property so persisted column widths/order do not wipe active multi-sort
        const stateWithoutSort = savedColState.map(({ sort, ...rest }: any) => rest);
        api.applyColumnState({ state: stateWithoutSort, applyOrder: true });
        setTimeout(() => {
          isApplyingStateRef.current = false;
        }, 100);
      }
    } catch (err) {
      isApplyingStateRef.current = false;
    }
  }, [colStateKey]);

  const saveCurrentColumnState = useCallback(() => {
    const api = gridRef.current?.api;
    if (!api || isApplyingStateRef.current) {
      return;
    }
    try {
      const state = api.getColumnState();
      if (state && state.length > 0) {
        setColumnStatePersist(colStateKey, state);
        const hidden = new Set<string>();
        for (const s of state) {
          if (s.hide) hidden.add(s.colId);
        }
        setHiddenCols(hidden);
      }
    } catch (err) {
      // ignore
    }
  }, [colStateKey, setColumnStatePersist]);

  const dataCols = useMemo<ColConfig[]>(() => {
    const ft = fileType ?? FILE_TYPES.unit_address;
    const brandPrefix: ColConfig[] = projectId ? [] : [{ field: "ProjectName", header: "Project", width: 220 }];
    if (ft === FILE_TYPES.hq_address) return projectId ? [...BRAND_COLS, ...HQ_ADDRESS_COLS] : [...brandPrefix, ...HQ_ADDRESS_COLS];
    if (ft === FILE_TYPES.partial_update) {
      const cols = (activeSubType ? PARTIAL_SUBTYPE_COLS[activeSubType] : undefined) ?? PARTIAL_UPDATE_COLS;
      return projectId ? cols : [...brandPrefix, ...cols];
    }
    return projectId ? [...BRAND_COLS, ...UNIT_ADDRESS_COLS] : [...brandPrefix, ...BRAND_COLS, ...UNIT_ADDRESS_COLS];
  }, [fileType, activeSubType, projectId]);

  useEffect(() => {
    loadUserPreferencesFromBackend().then(() => {
      applySavedColumnState();
    });
  }, [applySavedColumnState]);

  useEffect(() => {
    return () => { if (resizeTimer.current) clearTimeout(resizeTimer.current); };
  }, []);

  useEffect(() => {
    if (!showColPanel) return;
    const onDoc = (e: MouseEvent) => {
      if (!colPanelRef.current) return;
      if (!colPanelRef.current.contains(e.target as Node)) setShowColPanel(false);
    };
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [showColPanel]);

  useEffect(() => {
    onUnsavedChangesChange?.(changes.size > 0);
  }, [changes, onUnsavedChangesChange]);

  // Re-apply saved column state when real data finishes loading or records change
  useEffect(() => {
    if (!loading && records.length > 0) {
      const timer = setTimeout(() => {
        applySavedColumnState();
      }, 50);
      return () => clearTimeout(timer);
    }
  }, [loading, records, applySavedColumnState]);

  const toggleColVisibility = useCallback((field: string) => {
    const api = (gridRef.current as any)?.api;
    if (!api) return;
    setHiddenCols((prev) => {
      const next = new Set(prev);
      if (next.has(field)) {
        next.delete(field);
        try { api.setColumnsVisible([field], true); } catch { api.setColumnVisible?.(field, true); }
      } else {
        next.add(field);
        try { api.setColumnsVisible([field], false); } catch { api.setColumnVisible?.(field, false); }
      }
      try { setHiddenColumnsPersist(GRID_KEY, Array.from(next)); } catch { /* ignore */ }
      return next;
    });
    setTimeout(() => {
      try {
        api.sizeColumnsToFit();
        saveCurrentColumnState();
      } catch { /* ignore */ }
    }, 0);
  }, [setHiddenColumnsPersist, saveCurrentColumnState]);

  const chooserColumns = useMemo(() => {
    const api = (gridRef.current as any)?.api;
    const defs: any[] = api?.getColumnDefs?.() ?? [];
    if (defs.length > 0) return defs.map((d) => ({ field: d.field ?? d.colId ?? "", header: d.headerName ?? d.field ?? d.colId ?? "" }));
    return [
      { field: "_matchSummary", header: "Info" },
      { field: "_rowNum", header: "#" },
      { field: "_matchType", header: "Match Type" },
      ...dataCols.map(({ field, header }) => ({ field, header })),
      { field: "_outcome", header: "Outcome" },
      { field: "_reviewStatus", header: "Status" },
    ];
  }, [records, dataCols]);

  const filteredChooserColumns = useMemo(() => {
    const q = colSearch.trim().toLowerCase();
    if (!q) return chooserColumns;
    return chooserColumns.filter((c) => (String(c.header || c.field || "")).toLowerCase().includes(q) || String(c.field || "").toLowerCase().includes(q));
  }, [chooserColumns, colSearch]);

  const diffMap = useMemo(() => {
    const map = new Map<number, Set<string>>();
    records.forEach((r) => {
      const db = Array.isArray(r.ExistingData) && r.ExistingData[0] ? r.ExistingData[0] : null;
      if (!db) return;
      const diffs = new Set<string>();

      dataCols.forEach(({ field }) => {
        let inV = "";
        let dbV = "";

        if (CONTACT_FIELDS.includes(field)) {
          const incContacts = getRecordContacts(r);
          inV = getJoinedContactFieldValue(incContacts, field, r).trim().toLowerCase();
          if (!inV) {
            inV = String((r.IncomingData as any)?.[field] ?? "").trim().toLowerCase();
          }
          dbV = getJoinedContactFieldValue(db.Contacts || db.contacts || [], field, r).trim().toLowerCase();
          if (!dbV) {
            dbV = String(db[field] ?? "").trim().toLowerCase();
          }
        } else {
          inV = String((r.IncomingData as any)?.[field] ?? "").trim().toLowerCase();
          dbV = String(db[field] ?? "").trim().toLowerCase();
        }

        // A blank incoming value isn't a change (it can't overwrite the DB), so don't flag it.
        if (inV !== "" && inV !== dbV) {
          diffs.add(field);
        }
      });

      map.set(r.Id, diffs);
    });
    return map;
  }, [records, dataCols]);

  // Actual Real Row Data
  const rowData = useMemo<RowData[]>(() => {
    const rows: RowData[] = [];
    records.forEach((r) => {
      const md = r.MatchDetail;
      const scoresStr = md?.scores
        ? Object.entries(md.scores).map(([k, v]) => `${k}:${v}`).join(";")
        : "";
      const matchedFid = r.MatchedFranchiseeId ?? md?.matched_franchisee_id ?? md?.MatchedFranchiseeId;
      const recordChanges = changes.get(r.Id) ?? [];
      const outcomeChange = recordChanges.find((c) => c.field === "_outcome");
      const finalOutcome = outcomeChange ? (outcomeChange.newValue as string) : resolveFrontendOutcome(r.Outcome, matchedFid);
      const preAiOutcome = resolveFrontendOutcome(md?.original_outcome, matchedFid);
      const postAiOutcome = resolveFrontendOutcome(md?.post_ai_outcome ?? r.Outcome, matchedFid);
      const preAiRule = md?.pre_ai_rule_name ?? md?.rule_name ?? "";
      const aiReason = Array.isArray(r.AiReasoning) ? (r.AiReasoning[0] ?? "") : (r.AiReasoning ?? "");
      const summary = [
        finalOutcome ?? "",
        r.MatchType ?? "",
        md?.rule_name ?? "",
        scoresStr,
        aiReason,
        preAiOutcome ?? "",
        postAiOutcome ?? "",
        preAiRule ?? "",
      ].join("||");

      const isDbOnly = r.Outcome === "db_only";
      const dbItems = Array.isArray(r.ExistingData) ? r.ExistingData : [];

      if (!isDbOnly) {

        const scores = md?.scores ?? {};
        const statusChange = recordChanges.find((c) => c.field === "_reviewStatus");
        const finalStatus = statusChange ? (statusChange.newValue as string) : (r.ReviewStatus ?? "");

        const inc: RowData = {
          _key: `${r.Id}_inc`, _id: r.Id, _rowNum: r.RowNumber,
          _isIncoming: true, _isDbOnly: false, _reviewStatus: finalStatus,
          _outcome: finalOutcome, _dirty: recordChanges.length > 0, _matchSummary: summary,
          _matchType: r.MatchType ?? "", _candidateCount: dbItems.length,
          _dbIndex: -1, _selectUnit: false, _selectFranchisee: false, _hasUnitId: false,
          _rejectionReason: r.RejectionReason ?? undefined,
          _isXbrand: !!(r.MatchDetail?.xbrand_found),
          _xbrandBrands: Array.isArray(r.MatchDetail?.xbrand_brands)
            ? (r.MatchDetail.xbrand_brands as string[]).join(", ")
            : undefined,
          // Scores — contact falls back to contact_franchisee; company falls back to
          // franchisee_company then company_franchisee when unit_company is absent.
          _scoreAddr: scores.addr ?? null,
          _scoreContact: scores.contact ?? scores.contact_franchisee ?? null,
          _scoreCompany: scores.unit_company ?? scores.franchisee_company ?? scores.company_franchisee ?? null,
          _scoreContactFranchisee: scores.contact_franchisee ?? null,
          _scoreCompanyFranchisee: scores.company_franchisee ?? scores.franchisee_company ?? null,
          _scoreSources: md?.score_sources ?? undefined,
          _candidateScores: md?.candidate_scores ?? undefined,
        };
        const resolvedContacts = getRecordContacts(r, recordChanges);
        dataCols.forEach(({ field }) => {
          const directVal = (r.EditedData && field in r.EditedData)
            ? r.EditedData[field]
            : (r.IncomingData as any)?.[field] ?? null;

          const fieldChange = recordChanges.find((c) => c.field === field);
          if (fieldChange) {
            inc[field] = fieldChange.newValue;
          } else if (field === "ProjectName") {
            inc[field] = r.ProjectName ?? r.ProjectId ?? directVal;
          } else if (CONTACT_FIELDS.includes(field)) {
            const contactVal = getJoinedContactFieldValue(resolvedContacts, field, r);
            inc[field] = (contactVal && contactVal.trim() !== "") ? contactVal : (directVal ?? "");
          } else {
            inc[field] = directVal;
          }
        });
        rows.push(inc);
      }

      dbItems.forEach((db, idx) => {
        const candidateId = db.UnitId ?? db.OfficeId ?? db.ContactId;
        const recordChanges = changes.get(r.Id) ?? [];
        const statusChange = recordChanges.find((c) => c.field === "_reviewStatus");
        const finalStatus = statusChange ? (statusChange.newValue as string) : (r.ReviewStatus ?? "");
        const outcomeChange = recordChanges.find((c) => c.field === "_outcome");
        const finalOutcome = outcomeChange ? (outcomeChange.newValue as string) : resolveFrontendOutcome(r.Outcome, r.MatchedFranchiseeId);

        const hasUnitSelected =
          finalOutcome !== OUTCOMES.new_unit_new_franchisee &&
          finalOutcome !== OUTCOMES.new_unit_existing_franchisee;
        const hasFranSelected =
          finalOutcome !== OUTCOMES.new_unit_new_franchisee &&
          finalOutcome !== OUTCOMES.existing_unit_new_franchisee;

        const candScoreItem = md?.candidate_scores?.[idx] ?? md?.candidate_scores?.find((cs: any) => cs.candidate_index === idx);
        const candScores = candScoreItem?.scores ?? {};

        const dbRow: RowData = {
          _key: `${r.Id}_db_${idx}`, _id: r.Id, _rowNum: r.RowNumber,
          _isIncoming: false, _isDbOnly: isDbOnly,
          _reviewStatus: isDbOnly ? finalStatus : "", _outcome: isDbOnly ? (r.Outcome ?? "") : "",
          _dirty: false, _matchSummary: isDbOnly ? summary : "", _matchType: "",
          _candidateCount: dbItems.length, _dbIndex: idx,
          _selectUnit: hasUnitSelected && (selectedUnitMap.has(r.Id) ? selectedUnitMap.get(r.Id) : 0) === idx,
          _selectFranchisee: hasFranSelected && (selectedFranchiseeMap.has(r.Id) ? selectedFranchiseeMap.get(r.Id) : 0) === idx,
          _candidateId: candidateId != null ? Number(candidateId) : idx,
          _rejectionReason: r.RejectionReason ?? undefined,
          _isXbrand: !!(r.MatchDetail?.xbrand_found),
          _hasUnitId: db.UnitId != null,
          _scoreAddr: candScores.addr ?? null,
          _scoreContact: candScores.contact ?? candScores.contact_franchisee ?? null,
          _scoreCompany: candScores.unit_company ?? candScores.franchisee_company ?? candScores.company_franchisee ?? null,
          _scoreContactFranchisee: candScores.contact_franchisee ?? null,
          _scoreCompanyFranchisee: candScores.company_franchisee ?? null,
        };
        dataCols.forEach(({ field }) => {
          const directVal = db[field] ?? null;
          if (CONTACT_FIELDS.includes(field)) {
            const contactVal = getJoinedContactFieldValue(db.Contacts || db.contacts || [], field, r);
            dbRow[field] = (contactVal && contactVal.trim() !== "") ? contactVal : (directVal ?? "");
          } else {
            dbRow[field] = directVal;
          }
        });
        rows.push(dbRow);
      });
    });
    return rows;
  }, [records, dataCols, selectedUnitMap, selectedFranchiseeMap, gridKey, changes]);

  // Generate Skeleton (ghost loading rows) based on previous records count or default page sizes
  const skeletonRows = useMemo(() => {
    // Determine loading row counts. Fallback to 10 if there are no prior records loaded yet.
    const skeletonCount = records.length > 0 ? records.length * 2 : 10;
    return Array.from({ length: skeletonCount }).map((_, i) => ({
      _key: `loading_${i}`,
      _isLoading: true, // Marker to trigger SkeletonCell
    })) as unknown as RowData[];
  }, [records.length]);

  const colDefs = useMemo<ColDef<RowData>[]>(() => {
    const persisted = useUIStore.getState().hiddenColumns?.[GRID_KEY];
    const isHidden = (field: string) => {
      if (persisted) {
        return persisted.includes(field);
      }
      return ["_scoreAddr", "_scoreContact", "_scoreCompany", "_scoreContactFranchisee", "_scoreCompanyFranchisee"].includes(field);
    };

    const cols: ColDef<RowData>[] = [
      {
        field: "_matchSummary", headerName: "Info", width: 80, minWidth: 60,
        sortable: false, filter: false, editable: false,
        hide: isHidden("_matchSummary"),
        cellRendererSelector: (p) => p.data?._isLoading ? { component: SkeletonCell } : { component: MatchInfoCell },
      },
      {
        field: "_rowNum", headerName: "#", width: 80, minWidth: 60, filter: false, editable: false,
        sortable: false,
        hide: isHidden("_rowNum"),
        cellRendererSelector: (p) => p.data?._isLoading ? { component: SkeletonCell } : undefined,
        valueFormatter: (p) => p.data?._isIncoming || p.data?._isDbOnly ? String(p.value ?? "") : "",
        cellStyle: { color: "var(--muted-foreground)", fontSize: 11 },
      },
      {
        field: "_matchType", headerName: "Match Type", width: 140, minWidth: 100, filter: false, editable: false,
        hide: isHidden("_matchType"),
        cellRenderer: (p: any) => {
          if (p.data?._isLoading) return <SkeletonCell />;
          if (!p.data?._isIncoming) return null;
          const rawType: string = p.data?._matchType ?? "";
          const currentOutcome: string = p.data?._outcome ?? "";
          const label = MATCH_FILTER_OPTIONS.find((o) => o.value === rawType)?.label ?? rawType;

          // Detect when a new_record was manually overridden to an existing outcome
          const existingOutcomes = new Set([
            OUTCOMES.existing_unit_existing_franchisee,
            OUTCOMES.existing_unit_new_franchisee,
            OUTCOMES.existing_unit_transfer_franchisee,
            OUTCOMES.hq_existing_address,
            OUTCOMES.existing_contact_updated,
            OUTCOMES.updated_phone,
            OUTCOMES.updated_contact,
          ]);
          const isOverridden = rawType === "new_record" && existingOutcomes.has(currentOutcome as typeof OUTCOMES.existing_unit_existing_franchisee);

          if (isOverridden) {
            return (
              <span
                style={{ display: "flex", alignItems: "center", gap: 4, color: "#f97316", fontWeight: 600, fontSize: 11 }}
                title="Originally 'New Record' — outcome overridden to an existing-unit type by reviewer"
              >
                <span>↩</span>
                <span style={{ color: "var(--muted-foreground)", fontWeight: 400 }}>{label}</span>
                <span style={{ background: "#fff7ed", border: "1px solid #fed7aa", borderRadius: 4, padding: "1px 5px", fontSize: 10, color: "#ea580c" }}>Overridden</span>
              </span>
            );
          }
          return <span style={{ fontSize: 11 }}>{label}</span>;
        },
        valueFormatter: (p) => {
          if (!p.value) return "";
          return MATCH_FILTER_OPTIONS.find((o) => o.value === p.value)?.label ?? String(p.value);
        }
      },
      {
        field: "_outcome", headerName: "Outcome", width: 210, minWidth: 160, sortable: false, filter: false,
        hide: isHidden("_outcome"),
        editable: (p: any) => !p.data?._isLoading && !!p.data?._isIncoming && !p.data?._isDbOnly && p.data?._reviewStatus !== "applied" && (fileType === FILE_TYPES.unit_address || fileType === FILE_TYPES.hq_address) && !saving && !applyingSelected && !loading,
        cellEditor: "agSelectCellEditor",
        cellEditorParams: (_p: any): any => {
          if (fileType === FILE_TYPES.hq_address) return { values: [OUTCOMES.hq_existing_address, OUTCOMES.hq_new_address, OUTCOMES.review] };
          const opts = (OUTCOME_FILTER_OPTIONS[FILE_TYPES.unit_address] ?? []).filter(o => o.value !== "all" && o.value !== "db_only").map(o => o.value);
          return { values: opts };
        },
        cellRendererSelector: (p) => {
          if (p.data?._isLoading) return { component: SkeletonCell };
          return (p.data?._isIncoming || p.data?._isDbOnly) ? { component: OutcomeCell, params: { data: p.data } } : undefined;
        },
        valueFormatter: (p) => p.value ? (OUTCOME_LABEL[p.value as string]?.label ?? String(p.value)) : "",
      },
      {
        field: "_reviewStatus", headerName: "Status", width: 110, minWidth: 90, sortable: false, filter: false,
        hide: isHidden("_reviewStatus"),
        editable: (p) => !p.data?._isLoading && !!p.data?._isIncoming && !['applied', 'archived', 'completed'].includes(p.data?._reviewStatus) && !saving && !applyingSelected && !loading,
        cellEditor: "agSelectCellEditor",
        cellEditorParams: (p: any): any => {
          if (p.data?._isDbOnly) {
            return { values: ["approved", "pending"] };
          }
          return { values: REVIEW_OPTIONS };
        },
        cellRendererSelector: (p) => {
          if (p.data?._isLoading) return { component: SkeletonCell };
          return p.data?._isIncoming ? { component: StatusCell, params: { data: { ...p.data, _isIncoming: true } } } : undefined;
        },
        valueFormatter: (p) => p.data?._isDbOnly ? "" : (p.value ? p.value.charAt(0).toUpperCase() + p.value.slice(1) : "")
      },

      // ── Matching score columns ─────────────────────────────────────────────
      // All sortable=true so clicks fire onSortChanged → onSortRequested to the API.
      // Shown only on incoming rows (ScoreCell returns null for DB-candidate rows).
      ...(
        [
          { field: "_scoreAddr", headerName: SCORE_LABEL_MAP.addr + " Score" },
          { field: "_scoreContact", headerName: SCORE_LABEL_MAP.contact + " Score" },
          { field: "_scoreCompany", headerName: SCORE_LABEL_MAP.unit_company + " Score" },
          { field: "_scoreContactFranchisee", headerName: SCORE_LABEL_MAP.contact_franchisee + " Score" },
          { field: "_scoreCompanyFranchisee", headerName: SCORE_LABEL_MAP.company_franchisee + " Score" },
        ] as const
      ).map(({ field, headerName }): ColDef<RowData> => ({
        field,
        headerName,
        width: 140,
        minWidth: 140,
        sortable: true,
        filter: false,
        editable: false,
        hide: isHidden(field),
        cellStyle: { display: "flex", alignItems: "center", justifyContent: "center" },
        cellRendererSelector: (p) =>
          p.data?._isLoading
            ? { component: SkeletonCell }
            : { component: ScoreCell, params: { data: p.data } },
      })),

      ...(fileType === FILE_TYPES.unit_address ? [
        {
          field: "_selectUnit" as any, headerName: "Select Unit", width: 110, minWidth: 110, sortable: false, filter: false, editable: false,
          hide: isHidden("_selectUnit"),
          cellStyle: { padding: 0, display: "flex", alignItems: "center", justifyContent: "center" },
          cellRendererSelector: (p: any) => p.data?._isLoading ? { component: SkeletonCell } : { component: CandidateUnitRadioCell },
        },
        {
          field: "_selectFranchisee" as any, headerName: "Select Franchisee", width: 140, minWidth: 140, sortable: false, filter: false, editable: false,
          hide: isHidden("_selectFranchisee"),
          cellStyle: { padding: 0, display: "flex", alignItems: "center", justifyContent: "center" },
          cellRendererSelector: (p: any) => p.data?._isLoading ? { component: SkeletonCell } : { component: CandidateFranchiseeRadioCell },
        }
      ] : []),
      {
        field: "_markDelete" as any, headerName: "Delete Unit", width: 120, minWidth: 120, sortable: false, filter: false, editable: false,
        hide: isHidden("_markDelete"),
        cellStyle: { padding: 0, display: "flex", alignItems: "center", justifyContent: "center" },
        cellRendererSelector: (p: any) => p.data?._isLoading ? { component: SkeletonCell } : { component: MarkDeleteCell },
      },

      ...dataCols.map(({ field, header, minWidth, width, isLink }: any): ColDef<RowData> => {
        const base = minWidth ?? width ?? Math.max(60, Math.min(260, (header ? header.length : 10) * 12));
        const isContactModalField = fileType !== FILE_TYPES.partial_update && CONTACT_FIELDS.includes(field);
        return {
          field,
          headerName: header,
          width: Math.max(base, 140),
          minWidth: base,
          sortable: true, filter: false,
          hide: isHidden(field),
          editable: (p: any) => !p.data?._isLoading && !isLink && !!p.data?._isIncoming && !p.data?._isDbOnly && p.data?._reviewStatus !== "applied" && !isContactModalField && !saving && !applyingSelected && !loading,
          cellRendererSelector: (p) => {
            if (p.data?._isLoading) return { component: SkeletonCell };
            if (isLink) return { component: FranchiseeIdCell };
            return undefined;
          },
          ...(!isLink && { valueFormatter: (p: any) => p.value == null ? "" : String(p.value) }),
          cellStyle: (p: any): any => {
            if (p.data?._isLoading) return null;
            if (p.data?._isDbOnly) return { color: "var(--foreground)", fontStyle: "italic" };
            if (!p.data?._isIncoming) return { color: "var(--muted-foreground)", fontStyle: "italic" };
            const diffs = diffMap.get(p.data._id);
            const style: any = {};
            if (isContactModalField && p.data?._reviewStatus !== "applied") {
              style.cursor = "pointer";
              style.textDecoration = "underline";
              style.textDecorationStyle = "dotted";
            }
            if (diffs?.has(field)) {
              style.fontWeight = 600;
              style.color = "var(--hl-diff-fg)";
              style.background = "var(--hl-diff-bg)";
              style.boxShadow = "inset 0 0 0 1px var(--hl-diff-ring)";
              style.borderRadius = "4px";
            }
            return Object.keys(style).length > 0 ? style : null;
          },
        };
      })
    ];
    return cols;
  }, [diffMap, fileType]);

  const defaultColDef = useMemo<ColDef>(() => ({
    resizable: true, sortable: false, filter: false,
    wrapHeaderText: false, autoHeaderHeight: false,
    // By returning 0 for comparisons, we disable client-side data shuffling completely 
    // while keeping `sortable: true` headers available to trigger your API properly.
    comparator: () => 0,
  }), []);

  // Only the loading skeleton keeps an inline background; every other row state is a
  // palette class (hl-row-*) defined in styles/theme.css so light/dark stay in sync.
  const getRowStyle = useCallback((p: RowClassParams<RowData>): any => {
    if (p.data?._isLoading) return { background: "var(--background)" };
    return null;
  }, []);

  const getRowClass = useCallback((p: any) => {
    if (p.data?._isLoading) return undefined;
    // Both db_only and candidate rows use the same deletedCandidatesMap
    if (!p.data?._isIncoming) {
      const isDeleted = p.data?._candidateId != null && deletedCandidatesMap.get(p.data._id)?.has(p.data._candidateId);
      if (isDeleted) return "hl-row-deleted strike-through-row";
      return p.data?._isDbOnly ? "hl-row-dbonly" : "hl-row-db";
    }
    // Incoming rows: unsaved edits win over cross-brand so pending work is never hidden.
    if (p.data?._dirty) return "hl-row-unsaved";
    if (p.data?._isXbrand) return "hl-row-xbrand";
    return undefined;
  }, [deletedCandidatesMap]);

  const getRowHeight = useCallback((p: any): number => {
    if (p.data?._isLoading) return 38;
    return (p.data?._isIncoming || p.data?._isDbOnly) ? 38 : 30;
  }, []);

  const onBodyScroll = useCallback(() => {
    try { closeMatchInfoPopover(); } catch { /* ignore */ }
  }, []);

  const onCellValueChanged = useCallback((e: CellValueChangedEvent<RowData>) => {
    const { data, colDef, newValue, oldValue } = e;
    if (data?._isLoading || (!data?._isIncoming && !data?._isDbOnly) || newValue === oldValue) return;

    if (colDef.field === "_outcome" && data._isIncoming) {
      const rec = records.find((r) => r.Id === data._id);
      const dbItems = Array.isArray(rec?.ExistingData) ? rec.ExistingData : [];
      if (
        (newValue === OUTCOMES.existing_unit_existing_franchisee ||
          newValue === OUTCOMES.existing_unit_new_franchisee ||
          newValue === OUTCOMES.existing_unit_transfer_franchisee ||
          newValue === OUTCOMES.new_unit_existing_franchisee) &&
        dbItems.length === 0
      ) {
        toast.error(
          `Row ${data._rowNum}: Cannot select "${OUTCOME_LABEL[newValue as string]?.label ?? newValue
          }" because there are no candidate database records.`
        );
        e.node.setDataValue("_outcome", oldValue);
        return;
      }

      // Check if selected candidate is marked for deletion
      if (
        fileType === FILE_TYPES.unit_address &&
        (newValue === OUTCOMES.existing_unit_existing_franchisee ||
          newValue === OUTCOMES.existing_unit_new_franchisee ||
          newValue === OUTCOMES.existing_unit_transfer_franchisee ||
          newValue === OUTCOMES.new_unit_existing_franchisee)
      ) {
        let selIdx = 0;
        if (newValue === OUTCOMES.existing_unit_existing_franchisee || newValue === OUTCOMES.existing_unit_new_franchisee || newValue === OUTCOMES.existing_unit_transfer_franchisee) {
          selIdx = selectedUnitMap.get(data._id) ?? 0;
        } else if (newValue === OUTCOMES.new_unit_existing_franchisee) {
          selIdx = selectedFranchiseeMap.get(data._id) ?? 0;
        }
        const selectedCandidate = dbItems[selIdx];
        const candidateId = selectedCandidate?.unit_id ?? selectedCandidate?.office_id ?? selectedCandidate?.contact_id;
        const isDeleted = candidateId != null && !!deletedCandidatesMap.get(data._id)?.has(Number(candidateId));
        if (isDeleted) {
          toast.error(`Row ${data._rowNum}: Cannot select matching outcome because the selected candidate is marked for deletion.`);
          e.node.setDataValue("_outcome", oldValue);
          return;
        }
      }

      // When switching to "New Franchisee" (not transfer), clear the franchisee selection
      if (newValue === OUTCOMES.existing_unit_new_franchisee) {
        setSelectedFranchiseeMap((prev) => {
          const next = new Map(prev);
          next.delete(data._id);
          return next;
        });
      }
      // When switching to "Transfer Franchisee", pre-select franchisee at index 0 if not set
      if (newValue === OUTCOMES.existing_unit_transfer_franchisee) {
        setSelectedFranchiseeMap((prev) => {
          const next = new Map(prev);
          if (!next.has(data._id)) next.set(data._id, 0);
          return next;
        });
      }



      if (fileType === FILE_TYPES.hq_address && newValue === OUTCOMES.hq_existing_address) {
        const candidateId = dbItems[0]?.office_id;
        const isDeleted = candidateId != null && !!deletedCandidatesMap.get(data._id)?.has(Number(candidateId));
        if (isDeleted) {
          toast.error(`Row ${data._rowNum}: Cannot select "HQ – Existing Address" because the candidate is marked for deletion.`);
          e.node.setDataValue("_outcome", oldValue);
          return;
        }
      }

      outcomeOverrideRef.current.set(data._id, newValue as string);
      // Auto-adjust review status: review → pending, anything else → approved
      if (data._reviewStatus !== "applied") {
        const autoStatus = (newValue as string) === "review" ? "pending" : "approved";
        if (data._reviewStatus !== autoStatus) {
          e.node.setDataValue("_reviewStatus", autoStatus);
        }
      }
      gridRef.current?.api?.redrawRows();
    }

    setChanges((prev) => {
      const next = new Map(prev);
      const list = (next.get(data._id) ?? []).filter((c) => c.field !== colDef.field!);
      list.push({ recordId: data._id, field: colDef.field!, oldValue, newValue });
      next.set(data._id, list);
      return next;
    });

    // When a db_only row status → approved, auto-mark its candidate for deletion
    if (colDef.field === "_reviewStatus" && data._isDbOnly) {
      const cId = data._candidateId;
      if (cId != null) {
        setDeletedCandidatesMap((prev) => {
          const next = new Map(prev);
          const set = new Set(next.get(data._id) ?? []);
          if (newValue === "approved") {
            set.add(cId);
            next.set(data._id, set);
          } else {
            set.delete(cId);
            if (set.size === 0) next.delete(data._id); else next.set(data._id, set);
          }
          return next;
        });
        setChanges((prev) => {
          const next = new Map(prev);
          const list = (next.get(data._id) ?? []).filter((c) => c.field !== "_deletedCandidates");
          list.push({ recordId: data._id, field: "_deletedCandidates", oldValue: null, newValue: Date.now() });
          next.set(data._id, list);
          return next;
        });
        setTimeout(() => gridRef.current?.api?.redrawRows(), 0);
      }
    }

    e.node.setDataValue("_dirty", true);
  }, [records, fileType, deletedCandidatesMap, selectedUnitMap, selectedFranchiseeMap]);

  const onGridReady = useCallback((_e: GridReadyEvent) => {
    const api = gridRef.current?.api;
    try {
      const persisted: string[] | undefined = useUIStore.getState().hiddenColumns?.["brand_records_grid"];
      const savedColState: any[] | undefined = useUIStore.getState().columnState?.[colStateKey];

      if (savedColState && savedColState.length > 0) {
        // Restore saved column positions and widths (applyOrder: true to restore column order)
        try {
          api?.applyColumnState?.({ state: savedColState, applyOrder: true });
        } catch { }
      } else if (persisted) {
        // No position state yet — just restore hidden columns
        try {
          const allCols = api?.getColumnState() ?? [];
          if (allCols.length > 0) {
            const apply = allCols.map((c) => ({
              colId: c.colId,
              hide: persisted.includes(c.colId),
            }));
            api?.applyColumnState?.({ state: apply, applyOrder: false });
          }
        } catch { }
      }

      const state: any[] = api?.getColumnState?.() ?? [];
      const hidden = new Set<string>();
      for (const s of state) {
        if (s.hide) hidden.add(s.colId);
      }
      setHiddenCols(hidden);

      if (hidden.size > 0) {
        setTimeout(() => { try { api?.sizeColumnsToFit(); } catch { /* ignore */ } }, 0);
      }
    } catch { }
  }, [colStateKey]);

  // Save column positions after a drag ends (fires once per drag gesture)
  const onDragStopped = useCallback(() => {
    const api = gridRef.current?.api;
    if (!api) return;
    try {
      const state = api.getColumnState();
      if (state && state.length > 0) {
        setColumnStatePersist(colStateKey, state);
      }
    } catch { /* ignore */ }
  }, [colStateKey, setColumnStatePersist]);

  const lastSortRef = useRef<{ field: string | null; dir: string | null }>({ field: sortField ?? null, dir: sortDir ?? null });

  useEffect(() => {
    lastSortRef.current = { field: sortField ?? null, dir: sortDir ?? null };
  }, [sortField, sortDir]);

  // Synchronize AG Grid's visual column sort indicators with sortField prop
  useEffect(() => {
    const api = gridRef.current?.api;
    if (!api) return;

    try {
      const colState = api.getColumnState();
      if (!colState || colState.length === 0) return;

      if (!sortField) {
        const resetState = colState.map((c) => ({ colId: c.colId, sort: null }));
        api.applyColumnState({ state: resetState, defaultState: { sort: null } });
        return;
      }

      // Parse sortField (e.g. "_scoreAddr:desc,_scoreContact:desc" or "_scoreAddr")
      const sortSpecs: Array<{ colId: string; sort: "asc" | "desc" }> = sortField.split(",").map((item) => {
        const parts = item.trim().split(":");
        const colId = parts[0].trim();
        const dir = (parts[1] || sortDir || "asc").trim().toLowerCase() as "asc" | "desc";
        return { colId, sort: dir };
      });

      const apply = colState.map((c) => {
        const matched = sortSpecs.find((s) => s.colId === c.colId);
        return {
          colId: c.colId,
          sort: matched ? matched.sort : null,
        };
      });

      api.applyColumnState({ state: apply, applyOrder: false });
    } catch {
      // ignore
    }
  }, [sortField, sortDir]);

  // Clean AG Grid Multi-column sort handler
  const onSortChanged = useCallback((e: SortChangedEvent) => {
    try {
      if (e.source && e.source !== "uiColumnSorted") {
        return;
      }

      const colState = e.api.getColumnState();
      const sortedCols = colState.filter((c: any) => c.sort != null);

      if (sortedCols.length === 0) {
        if (lastSortRef.current.field === null && lastSortRef.current.dir === null) return;
        lastSortRef.current = { field: null, dir: null };
        onSortRequested?.(null, null);
        return;
      }

      if (sortedCols.length === 1) {
        const field = sortedCols[0].colId;
        const dir = sortedCols[0].sort as "asc" | "desc";
        if (lastSortRef.current.field === field && lastSortRef.current.dir === dir) return;
        lastSortRef.current = { field, dir };
        onSortRequested?.(field, dir);
        return;
      }

      // Multi-column sorting: format as field:dir,field:dir
      const multiSortSpec = sortedCols.map((c: any) => `${c.colId}:${c.sort}`).join(",");
      const primaryDir = (sortedCols[0].sort as "asc" | "desc") || "desc";

      if (lastSortRef.current.field === multiSortSpec) return;
      lastSortRef.current = { field: multiSortSpec, dir: primaryDir };
      onSortRequested?.(multiSortSpec, primaryDir);
    } catch {
      // ignore
    }
  }, [onSortRequested]);

  const postSortRows = useCallback((params: { nodes: any[] }) => {
    const nodes = params.nodes;
    // Skip logical restitching if we are displaying dummy skeletons
    if (nodes.length === 0 || nodes[0].data?._isLoading) return;

    const groupMap = new Map<number, any[]>();
    const groupOrder: number[] = [];
    for (const node of nodes) {
      const rn: number = node.data?._id ?? 0;
      if (!groupMap.has(rn)) { groupMap.set(rn, []); groupOrder.push(rn); }
      groupMap.get(rn)!.push(node);
    }
    let i = 0;
    for (const rn of groupOrder) {
      const pair = groupMap.get(rn)!;
      pair.sort((a, b) =>
        (b.data._isIncoming ? 1 : 0) - (a.data._isIncoming ? 1 : 0)
      );
      for (const node of pair) nodes[i++] = node;
    }
  }, []);

  const handleDiscard = useCallback(() => {
    setChanges(new Map());
    setSaveError(null);
    setSaveSuccess(false);
    setBulkOutcome("");
    setBulkStatus("");
    setSelectedRowIds(new Set());
    setSelectedDbOnlyIds(new Set());
    outcomeOverrideRef.current.clear();

    const unitMap = new Map<number, number>();
    const franMap = new Map<number, number>();
    const delMap = new Map<number, Set<number>>();
    records.forEach((r) => {
      const dbItems = Array.isArray(r.ExistingData) ? r.ExistingData : [];
      const matchedUnitId = r.MatchDetail?.matched_unit_id;
      const matchedFrId = r.MatchedFranchiseeId ?? r.MatchDetail?.matched_franchisee_id;

      if (matchedUnitId != null && dbItems.length > 0) {
        const idx = dbItems.findIndex((db) => (db as any).UnitId === matchedUnitId);
        if (idx !== -1) {
          unitMap.set(r.Id, idx);
        }
      }
      if (dbItems.length >= 1 && !unitMap.has(r.Id)) {
        const firstUnitIdx = dbItems.findIndex((db) => (db as any).UnitId != null);
        unitMap.set(r.Id, firstUnitIdx !== -1 ? firstUnitIdx : 0);
      }

      if (matchedFrId != null && dbItems.length > 0) {
        const idx = dbItems.findIndex((db) => (db as any).FranchiseeId === matchedFrId);
        if (idx !== -1) {
          franMap.set(r.Id, idx);
        }
      }
      if (dbItems.length >= 1 && !franMap.has(r.Id)) {
        franMap.set(r.Id, 0);
      }

      // Reset deleted candidates from records MatchDetail
      // db_only records also use deleted_candidate_ids for their delete flag
      const savedDeleted = r.MatchDetail?.deleted_candidate_ids;
      if (Array.isArray(savedDeleted) && savedDeleted.length > 0) {
        delMap.set(r.Id, new Set(savedDeleted.map(id => Number(id))));
      }
    });

    setSelectedUnitMap(unitMap);
    setSelectedFranchiseeMap(franMap);
    setDeletedCandidatesMap(delMap);
    // Remount the grid — rowData is re-derived from the unchanged records prop,
    // so all cells reset to original server values without any refetch.
    setGridKey((k) => k + 1);
  }, [records]);

  const handleSave = useCallback(async () => {
    if (changes.size === 0) return;
    setSaving(true); setSaveError(null); setSaveSuccess(false);

    // Frontend validation loop
    const validationErrors: string[] = [];
    for (const recordId of changes.keys()) {
      const rec = records.find((r) => r.Id === recordId);
      if (!rec) continue;

      const dbItems = Array.isArray(rec.ExistingData) ? rec.ExistingData : [];
      const outcomeChange = changes.get(recordId)?.find((c) => c.field === "_outcome");
      const finalOutcome = outcomeChange ? (outcomeChange.newValue as string) : (rec.Outcome ?? "");
      const unitIdx = selectedUnitMap.get(recordId) ?? 0;
      const franIdx = selectedFranchiseeMap.get(recordId) ?? 0;

      if (finalOutcome === OUTCOMES.existing_unit_existing_franchisee || finalOutcome === OUTCOMES.existing_unit_new_franchisee || finalOutcome === OUTCOMES.existing_unit_transfer_franchisee) {
        if (dbItems.length === 0) {
          validationErrors.push(`Row ${rec.RowNumber}: Outcome "${OUTCOME_LABEL[finalOutcome]?.label ?? finalOutcome}" requires an existing database record to match, but none are available.`);
        } else {
          const chosenUnit = dbItems[unitIdx];
          if (!chosenUnit || ((chosenUnit as any).UnitId == null && (chosenUnit as any).OfficeId == null && (chosenUnit as any).ContactId == null)) {
            validationErrors.push(`Row ${rec.RowNumber}: You must select an existing unit candidate in the "Match Unit" column.`);
          } else {
            const chosenUnitId = (chosenUnit as any).UnitId ?? (chosenUnit as any).OfficeId ?? (chosenUnit as any).ContactId;
            const isUnitDeleted = chosenUnitId != null && !!deletedCandidatesMap.get(recordId)?.has(Number(chosenUnitId));
            if (isUnitDeleted) {
              validationErrors.push(`Row ${rec.RowNumber}: The selected unit candidate in the "Match Unit" column cannot be marked for deletion.`);
            }
          }
        }
      }

      // For transfer franchisee, also validate franchisee selection
      if (finalOutcome === OUTCOMES.existing_unit_existing_franchisee || finalOutcome === OUTCOMES.new_unit_existing_franchisee || finalOutcome === OUTCOMES.existing_unit_transfer_franchisee) {
        if (dbItems.length === 0) {
          validationErrors.push(`Row ${rec.RowNumber}: Outcome "${OUTCOME_LABEL[finalOutcome]?.label ?? finalOutcome}" requires an existing database record to match, but none are available.`);
        } else {
          const chosenFran = dbItems[franIdx];
          if (!chosenFran || (chosenFran as any).FranchiseeId == null) {
            validationErrors.push(`Row ${rec.RowNumber}: You must select an existing franchisee candidate in the "Match Franchisee" column.`);
          } else {
            const chosenFranId = (chosenFran as any).UnitId ?? (chosenFran as any).OfficeId ?? (chosenFran as any).ContactId;
            const isFranDeleted = chosenFranId != null && !!deletedCandidatesMap.get(recordId)?.has(Number(chosenFranId));
            if (isFranDeleted) {
              validationErrors.push(`Row ${rec.RowNumber}: The selected franchisee candidate in the "Match Franchisee" column cannot be marked for deletion.`);
            }
          }
        }
      }
    }

    if (validationErrors.length > 0) {
      setSaving(false);
      const errorMsg = validationErrors.join(" · ");
      setSaveError(errorMsg);
      toast.error("Validation failed: " + validationErrors[0], {
        description: validationErrors.length > 1 ? `And ${validationErrors.length - 1} other validation error(s).` : undefined,
      });
      return;
    }

    const errors: string[] = [];
    const updatedRecords: RecordResponse[] = [];

    for (const [recordId, fieldChanges] of changes.entries()) {
      const rec = records.find((r) => r.Id === recordId);
      if (!rec) continue;
      const payload: ReviewRecordRequest = {
        ReviewStatus: rec.ReviewStatus as any,
        EditedData: rec.EditedData ? { ...rec.EditedData } : undefined,
        RejectionReason: rec.RejectionReason ?? undefined,
        // For db_only records, DeletedCandidateIds contains the unit/office/contact id to delete
        DeletedCandidateIds: Array.from(deletedCandidatesMap.get(recordId) ?? []),
      };

      const outcomeChange = fieldChanges.find((c) => c.field === "_outcome");
      const finalOutcome = outcomeChange ? (outcomeChange.newValue as string) : (rec.Outcome ?? "");

      for (const ch of fieldChanges) {
        if (ch.field === "_reviewStatus") {
          payload.ReviewStatus = ch.newValue as any;
        } else if (ch.field === "_outcome") {
          payload.NewOutcome = ch.newValue as string;
        } else if (ch.field === "_selectUnit" || ch.field === "_selectFranchisee") {
          // Skip adding AgGrid UI candidate selection fields to EditedData payload
        } else if (ch.field === "_deletedCandidates") {
          // Skip UI marker field
        } else {
          payload.EditedData = payload.EditedData ?? {};
          payload.EditedData[ch.field] = ch.newValue;
        }
      }

      if (finalOutcome === OUTCOMES.existing_unit_new_franchisee || finalOutcome === OUTCOMES.new_unit_new_franchisee) {
        payload.NewMatchedFranchiseeId = null;
      }
      // Transfer franchisee: resolve back to existing_unit_new_franchisee with a MatchedFranchiseeId
      if (finalOutcome === OUTCOMES.existing_unit_transfer_franchisee) {
        payload.NewOutcome = OUTCOMES.existing_unit_new_franchisee;
      }

      if (fileType === FILE_TYPES.unit_address) {
        const dbItems = Array.isArray(rec.ExistingData) ? rec.ExistingData : [];
        const unitIdx = selectedUnitMap.get(recordId) ?? 0;
        const franIdx = selectedFranchiseeMap.get(recordId) ?? 0;
        const selectedFrIndex = selectedFranchiseeMap.get(recordId);
        const originalFrId = rec.MatchedFranchiseeId ?? null;

        if (finalOutcome === OUTCOMES.new_unit_new_franchisee) {
          payload.SelectedCandidateUnitId = null;
          payload.NewMatchedFranchiseeId = null;
        } else if (finalOutcome === OUTCOMES.existing_unit_new_franchisee) {
          // Truly new franchisee: select the unit, clear the franchisee link
          if (dbItems.length === 1) {
            payload.SelectedCandidateUnitId = (dbItems[0] as any)?.UnitId ?? null;
            payload.NewMatchedFranchiseeId = null;
          } else if (dbItems.length > 1) {
            payload.SelectedCandidateUnitId = (dbItems[unitIdx] as any)?.UnitId ?? null;
            payload.NewMatchedFranchiseeId = null;
          }
        } else if (finalOutcome === OUTCOMES.existing_unit_transfer_franchisee) {
          // Transfer: select the unit AND set a new MatchedFranchiseeId from the chosen franchisee candidate
          if (dbItems.length === 1) {
            payload.SelectedCandidateUnitId = (dbItems[0] as any)?.UnitId ?? null;
            payload.NewMatchedFranchiseeId = (dbItems[0] as any)?.FranchiseeId ?? null;
          } else if (dbItems.length > 1) {
            payload.SelectedCandidateUnitId = (dbItems[unitIdx] as any)?.UnitId ?? null;
            const selectedFrIndex = selectedFranchiseeMap.get(recordId);
            if (selectedFrIndex !== undefined) {
              payload.NewMatchedFranchiseeId = (dbItems[selectedFrIndex] as any)?.FranchiseeId ?? null;
            } else {
              payload.NewMatchedFranchiseeId = null;
            }
          }
        } else if (finalOutcome === OUTCOMES.existing_unit_existing_franchisee) {
          if (dbItems.length === 1) {
            payload.SelectedCandidateUnitId = (dbItems[0] as any)?.UnitId ?? null;
            payload.NewMatchedFranchiseeId = (dbItems[0] as any)?.FranchiseeId ?? null;
          } else if (dbItems.length > 1) {
            payload.SelectedCandidateUnitId = (dbItems[unitIdx] as any)?.UnitId ?? null;
            payload.NewMatchedFranchiseeId = (dbItems[franIdx] as any)?.FranchiseeId ?? null;
          } else {
            // No db candidates (record was originally new_record with no matches).
            // Use the stored MatchedFranchiseeId/SelectedCandidateUnitId from the record itself
            // so the backend update path can resolve the unit.
            payload.SelectedCandidateUnitId = rec.MatchedUnitId ?? rec.MatchDetail?.matched_unit_id ?? rec.MatchDetail?.MatchedUnitId ?? null;
            payload.NewMatchedFranchiseeId = rec.MatchedFranchiseeId ?? null;
          }
        } else if (finalOutcome === OUTCOMES.new_unit_existing_franchisee) {
          payload.SelectedCandidateUnitId = null;
          if (dbItems.length === 1) {
            payload.NewMatchedFranchiseeId = (dbItems[0] as any)?.FranchiseeId ?? null;
          } else if (dbItems.length > 1) {
            payload.NewMatchedFranchiseeId = (dbItems[franIdx] as any)?.FranchiseeId ?? null;
          } else {
            // Fallback: use stored matched franchisee id
            payload.NewMatchedFranchiseeId = rec.MatchedFranchiseeId ?? null;
          }
        }
      }

      try {
        const updatedRecord = await reviewService.reviewRecord(recordId, payload);
        updatedRecords.push(updatedRecord);
      } catch (err: any) {
        const d = err?.response?.data?.detail;
        errors.push(`Row ${rec.RowNumber}: ${typeof d === "string" ? d : "save failed"}`);
      }
    }

    setSaving(false);
    if (errors.length > 0) {
      setSaveError(errors.join(" · "));
    } else {
      setSaveSuccess(true);
      setChanges(new Map());
      setTimeout(() => setSaveSuccess(false), 3000);
      onRecordsUpdated?.(updatedRecords);
    }
  }, [changes, records, onRecordsUpdated, fileType, selectedUnitMap, selectedFranchiseeMap, deletedCandidatesMap]);

  const handleBulkApproveDbOnly = useCallback(() => {
    if (selectedDbOnlyIds.size === 0) return;
    selectedDbOnlyIds.forEach((recordId) => {
      const node = gridRef.current?.api?.getRowNode(`${recordId}_db_0`);
      if (!node || node.data?._reviewStatus === "applied") return;
      // Set status to approved
      node.setDataValue("_reviewStatus", "approved");
    });
    gridRef.current?.api?.deselectAll();
  }, [selectedDbOnlyIds]);

  const handleSingleDeleteDbOnlyConfirm = useCallback(async () => {
    if (!dbOnlyDeleteCandidate) return;
    setDeletingCandidate(true);
    const { recordId, candidateId } = dbOnlyDeleteCandidate;
    try {
      await reviewService.reviewRecord(recordId, {
        ReviewStatus: "approved",
        DeletedCandidateIds: [candidateId],
      });
      toast.success("Successfully deleted database record.");
      setDbOnlyDeleteCandidate(null);
      onRecordsUpdated?.([], [recordId]); // remove deleted row locally
    } catch (err: any) {
      toast.error(`Failed to delete record ${recordId}: ${err?.message || err}`);
    } finally {
      setDeletingCandidate(false);
    }
  }, [dbOnlyDeleteCandidate, onRecordsUpdated]);

  const handleDeleteDbOnlyConfirm = useCallback(async () => {
    if (selectedDbOnlyIds.size === 0) return;
    setDeletingDb(true);
    let successCount = 0;
    const errors: string[] = [];
    const deletedIds: number[] = [];

    // Loop and delete each selected db_only record
    for (const recordId of Array.from(selectedDbOnlyIds)) {
      try {
        await reviewService.reviewRecord(recordId, {
          ReviewStatus: "approved",
          DeletedCandidateIds: [-recordId],
        });
        successCount++;
        deletedIds.push(recordId);
      } catch (err: any) {
        errors.push(`Failed to delete record ${recordId}`);
      }
    }

    setDeletingDb(false);
    setDeleteDbConfirmOpen(false);
    gridRef.current?.api?.deselectAll();

    if (successCount > 0) {
      toast.success(`Successfully deleted ${successCount} database record(s).`);
      onRecordsUpdated?.([], deletedIds); // remove deleted rows locally
    }
    if (errors.length > 0) {
      toast.error(errors.join(", "));
    }
  }, [selectedDbOnlyIds, onRecordsUpdated]);

  const handleBulkApply = useCallback(() => {
    if (!bulkOutcome || selectedRowIds.size === 0) return;
    selectedRowIds.forEach((recordId) => {
      const node = gridRef.current?.api?.getRowNode(`${recordId}_inc`);
      if (!node || node.data?._outcome === bulkOutcome) return;
      node.setDataValue("_outcome", bulkOutcome);
    });
    gridRef.current?.api?.deselectAll();
    setBulkOutcome("");
  }, [bulkOutcome, selectedRowIds]);

  const handleBulkStatusApply = useCallback(() => {
    if (!bulkStatus || selectedRowIds.size === 0) return;
    selectedRowIds.forEach((recordId) => {
      const node = gridRef.current?.api?.getRowNode(`${recordId}_inc`);
      if (!node || node.data?._reviewStatus === bulkStatus) return;
      if (['applied', 'archived', 'completed'].includes(node.data?._reviewStatus)) return;
      node.setDataValue("_reviewStatus", bulkStatus);
    });
    gridRef.current?.api?.deselectAll();
    setBulkStatus("");
  }, [bulkStatus, selectedRowIds]);

  const gridContext = useMemo(() => ({
    fileType,
    selectedUnitMap,
    selectedFranchiseeMap,
    onSelectUnit,
    onSelectFranchisee,
    outcomeOverrideRef,
    records,
    deletedCandidatesMap,
    onToggleMarkDelete,
    saving,
    applyingSelected,
    loading,
  }), [fileType, selectedUnitMap, selectedFranchiseeMap, onSelectUnit, onSelectFranchisee, records, deletedCandidatesMap, onToggleMarkDelete, saving, applyingSelected, loading]);

  const changedCount = changes.size;

  return (
    <div className="flex flex-col gap-2">
      {/* DB-Only Warning Modal */}
      {dbOnlyWarningOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-lg overflow-hidden animate-in zoom-in-95 duration-200">
            {/* Header */}
            <div className="flex items-start gap-4 px-6 pt-6 pb-4">
              <div className="size-11 rounded-full bg-amber-100 flex items-center justify-center shrink-0 mt-0.5">
                <Database className="size-5 text-amber-600" />
              </div>
              <div>
                <h3 className="font-bold text-foreground text-lg leading-tight">DB-Only view — not the final list</h3>
                <p className="text-sm text-muted-foreground mt-1">
                  This view shows records that exist in the live database but were <strong>not present</strong> in the latest import file.
                </p>
              </div>
            </div>
            {/* Body */}
            <div className="px-6 pb-4 space-y-3">
              <div className="flex items-start gap-3 rounded-xl bg-amber-50 border border-amber-200 px-4 py-3 text-sm text-amber-800">
                <TriangleAlert className="size-4 shrink-0 mt-0.5 text-amber-500" />
                <span>
                  <strong>This may not be the complete final list.</strong> Records that are still in <em>Approved</em> or <em>Pending</em> status from earlier imports may not yet have been applied to the database. The DB-Only list only reflects what is currently in the live database — not what will be there after all pending changes are applied.
                </span>
              </div>
              <div className="flex items-start gap-3 rounded-xl bg-blue-50 border border-blue-200 px-4 py-3 text-sm text-blue-800">
                <AlertCircle className="size-4 shrink-0 mt-0.5 text-blue-500" />
                <span>
                  To see the definitive list, ensure all <strong>Approved</strong> and <strong>Pending</strong> records have had <strong>"Apply to DB"</strong> run first.
                </span>
              </div>
            </div>
            {/* Actions */}
            <div className="flex gap-3 px-6 py-4 border-t border-border justify-end">
              <Button variant="outline" className="h-10 px-5 text-sm" onClick={() => setDbOnlyWarningOpen(false)}>
                Cancel
              </Button>
              <Button
                className="h-10 px-6 text-sm bg-amber-600 hover:bg-amber-700 text-white"
                onClick={() => { setDbOnlyWarningOpen(false); onDbOnlyChange(true); }}
              >
                Continue Anyway
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Apply Selected confirmation modal */}
      {applySelectedConfirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="bg-white rounded-md shadow-2xl w-full max-w-md overflow-hidden animate-in zoom-in-95 duration-200">
            <div className="flex items-start gap-4 px-6 pt-6 pb-4">
              <div className="size-11 rounded-full bg-amber-100 flex items-center justify-center shrink-0 mt-0.5 animate-pulse">
                <TriangleAlert className="size-5 text-amber-600" />
              </div>
              <div className="flex-1">
                <h3 className="font-bold text-foreground text-lg leading-tight">Apply selected records?</h3>
                <p className="text-sm text-muted-foreground mt-2">
                  Are you sure you want to apply the <strong>{approvedIdsToApply.length}</strong> selected approved record(s) directly to the database? This action cannot be undone.
                </p>
              </div>
            </div>
            <div className="flex items-center justify-end gap-2 px-6 py-4 bg-muted/30 border-t border-border/50">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setApplySelectedConfirmOpen(false)}
                className="h-9 px-4 cursor-pointer"
              >
                Cancel
              </Button>
              <Button
                className="h-9 px-4 cursor-pointer gap-1.5 bg-amber-600 hover:bg-amber-700 text-white border-0"
                onClick={() => { setApplySelectedConfirmOpen(false); setApplySelectedFinalConfirmOpen(true); }}
              >
                <Upload className="size-3.5" />
                Yes, Apply Selected
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Final apply-selected confirmation modal */}
      {applySelectedFinalConfirmOpen && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4">
          <div className="bg-white rounded-md shadow-2xl w-full max-w-md overflow-hidden animate-in zoom-in-95 duration-200">
            <div className="flex items-start gap-4 px-6 pt-6 pb-4">
              <div className="size-11 rounded-full bg-amber-100 flex items-center justify-center shrink-0 mt-0.5 animate-pulse">
                <TriangleAlert className="size-5 text-amber-600" />
              </div>
              <div className="flex-1">
                <h3 className="font-bold text-foreground text-lg leading-tight">Are you sure?</h3>
                <p className="text-sm text-muted-foreground mt-2">
                  This will update/insert records into the franchisee application.
                </p>
              </div>
            </div>
            <div className="flex items-center justify-end gap-2 px-6 py-4 bg-muted/30 border-t border-border/50">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setApplySelectedFinalConfirmOpen(false)}
                className="h-9 px-4 cursor-pointer"
              >
                Cancel
              </Button>
              <Button
                className="h-9 px-4 cursor-pointer gap-1.5 bg-amber-600 hover:bg-amber-700 text-white border-0"
                onClick={() => { setApplySelectedFinalConfirmOpen(false); handleApplySelectedConfirm(); }}
              >
                <Upload className="size-3.5" />
                Yes, Apply Selected
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Delete DB confirmation modal */}
      {deleteDbConfirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="bg-white rounded-md shadow-2xl w-full max-w-md overflow-hidden animate-in zoom-in-95 duration-200">
            <div className="flex items-start gap-4 px-6 pt-6 pb-4">
              <div className="size-11 rounded-full bg-red-100 flex items-center justify-center shrink-0 mt-0.5 animate-pulse">
                <TriangleAlert className="size-5 text-red-600" />
              </div>
              <div className="flex-1">
                <h3 className="font-bold text-foreground text-lg leading-tight">Delete selected database record(s)?</h3>
                <p className="text-sm text-muted-foreground mt-2">
                  Are you sure you want to permanently delete the <strong>{selectedDbOnlyIds.size}</strong> selected record(s) from the database? This action cannot be undone.
                </p>
              </div>
            </div>
            <div className="flex items-center justify-end gap-2 px-6 py-4 bg-muted/30 border-t border-border/50">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setDeleteDbConfirmOpen(false)}
                className="h-9 px-4 cursor-pointer"
                disabled={deletingDb}
              >
                Cancel
              </Button>
              <Button
                className="h-9 px-4 cursor-pointer gap-1.5 bg-red-600 hover:bg-red-700 text-white border-0"
                onClick={handleDeleteDbOnlyConfirm}
                disabled={deletingDb}
              >
                {deletingDb ? <Loader2 className="size-3.5 animate-spin" /> : null}
                Yes, Delete
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Delete Single DB Candidate confirmation modal */}
      {dbOnlyDeleteCandidate && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="bg-white rounded-md shadow-2xl w-full max-w-md overflow-hidden animate-in zoom-in-95 duration-200">
            <div className="flex items-start gap-4 px-6 pt-6 pb-4">
              <div className="size-11 rounded-full bg-red-100 flex items-center justify-center shrink-0 mt-0.5 animate-pulse">
                <TriangleAlert className="size-5 text-red-600" />
              </div>
              <div className="flex-1">
                <h3 className="font-bold text-foreground text-lg leading-tight">Delete database record?</h3>
                <p className="text-sm text-muted-foreground mt-2">
                  Are you sure you want to permanently delete this record from the database? This action cannot be undone.
                </p>
              </div>
            </div>
            <div className="flex items-center justify-end gap-2 px-6 py-4 bg-muted/30 border-t border-border/50">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setDbOnlyDeleteCandidate(null)}
                className="h-9 px-4 cursor-pointer"
                disabled={deletingCandidate}
              >
                Cancel
              </Button>
              <Button
                className="h-9 px-4 cursor-pointer gap-1.5 bg-red-600 hover:bg-red-700 text-white border-0"
                onClick={handleSingleDeleteDbOnlyConfirm}
                disabled={deletingCandidate}
              >
                {deletingCandidate ? <Loader2 className="size-3.5 animate-spin" /> : null}
                Yes, Delete
              </Button>
            </div>
          </div>
        </div>
      )}



      {/* Legend & Options Unified Card */}
      <div className="flex flex-wrap items-center justify-between gap-4 px-4 py-4 bg-white border border-slate-200/80 rounded-sm shadow-[0_2px_8px_-3px_rgba(0,0,0,0.05)] text-[11px] text-slate-500 shrink-0">

        {/* Left: Legend columns */}
        <div className="flex flex-col gap-y-2 text-[11px] text-slate-500 max-w-[75%]">
          {/* Row 1: Status Colors */}
          <div className="flex flex-wrap gap-x-5 gap-y-1.5 items-center">
            <span className="flex items-center gap-1.5">
              <span className="inline-block size-3 rounded-sm border border-slate-300 bg-white shrink-0" />
              Row = Incoming (editable)
            </span>
            <span className="flex items-center gap-1.5 font-medium">
              <HlSwatch bg="var(--hl-db-bg)" bar="var(--hl-db-bar)" />
              Row = Current DB (read-only)
            </span>
            <span className="flex items-center gap-1.5 font-medium">
              <span
                className="inline-block size-3 rounded-sm shrink-0"
                style={{ background: "var(--hl-diff-bg)", boxShadow: "inset 0 0 0 1px var(--hl-diff-ring)" }}
              />
              Cell = differs from DB
            </span>
            {fileType === FILE_TYPES.hq_address ? (
              <span className="flex items-center gap-1.5 font-medium">
                <HlSwatch bg="var(--hl-dbonly-bg)" bar="var(--hl-dbonly-bar)" />
                Row = HQ office in DB not referenced in file
              </span>
            ) : (
              <span className="flex items-center gap-1.5 font-medium">
                <HlSwatch bg="var(--hl-dbonly-bg)" bar="var(--hl-dbonly-bar)" />
                Row = DB only records
              </span>
            )}
            <span className="flex items-center gap-1.5 font-medium">
              <HlSwatch bg="var(--hl-deleted-bg)" bar="var(--hl-deleted-bar)" />
              Row = mark as deleted
            </span>
            <span className="flex items-center gap-1.5 font-medium">
              <HlSwatch bg="var(--hl-xbrand-bg)" bar="var(--hl-xbrand-bar)" />
              Row = Cross brand match
            </span>
            <span className="flex items-center gap-1.5 font-medium">
              <HlSwatch bg="var(--hl-unsaved-bg)" bar="var(--hl-unsaved-bar)" />
              Row = Unsaved changes
            </span>
            <span className="flex items-center gap-1.5 font-medium">
              <span
                className="inline-block size-3 rounded-sm shrink-0"
                style={{ background: "var(--hl-selected)", outline: "2px solid var(--hl-selected-ring)", outlineOffset: -2 }}
              />
              Row = Selected (checked)
            </span>
          </div>

          {/* Row 2: Match Selection Indicators */}
          {fileType === FILE_TYPES.unit_address && (
            <div className="flex flex-wrap gap-x-5 gap-y-1.5 items-center border-t border-slate-100 pt-1.5">
              <span className="flex items-center gap-1.5 font-medium">
                <span
                  style={{
                    height: 12,
                    width: 12,
                    borderRadius: "50%",
                    border: "2px solid var(--primary)",
                    display: "inline-flex",
                    alignItems: "center",
                    justifyContent: "center",
                    backgroundColor: "color-mix(in srgb, var(--primary) 8%, white)",
                  }}
                >
                  <span
                    style={{
                      height: 5,
                      width: 5,
                      borderRadius: "50%",
                      backgroundColor: "var(--primary)",
                    }}
                  />
                </span>
                Select Unit = candidate contains existing unit record
              </span>
              <span className="flex items-center gap-1.5 font-medium">
                <span
                  style={{
                    height: 12,
                    width: 12,
                    borderRadius: "50%",
                    border: "2px solid #10b981",
                    display: "inline-flex",
                    alignItems: "center",
                    justifyContent: "center",
                    backgroundColor: "color-mix(in srgb, #10b981 8%, white)",
                  }}
                >
                  <span
                    style={{
                      height: 5,
                      width: 5,
                      borderRadius: "50%",
                      backgroundColor: "#10b981",
                    }}
                  />
                </span>
                Select Franchisee = candidate represents franchisee (transfer target)
              </span>
            </div>
          )}
        </div>

        {/* Right: Checkboxes + switches */}
        <div className="flex items-center gap-4.5 shrink-0">
          {/* Exclude approved */}
          {!dbOnly && (
            <label className="flex items-center gap-2 cursor-pointer select-none">
              <Switch
                checked={excludeApproved}
                disabled={saving || applyingSelected || loading}
                onCheckedChange={(v) => {
                  if (changes.size > 0) { toast.error("You have unsaved changes. Please save or discard them before changing filters."); return; }
                  onExcludeApprovedChange(v);
                }}
                className="cursor-pointer animate-in"
              />
              <span className="text-xs font-semibold text-slate-600">Exclude approved</span>
            </label>
          )}


          {!dbOnly && (
            <label className="flex items-center gap-2 cursor-pointer select-none">
              <Switch
                checked={excludeApplied}
                disabled={saving || applyingSelected || loading}
                onCheckedChange={(v) => {
                  if (changes.size > 0) { toast.error("You have unsaved changes. Please save or discard them before changing filters."); return; }
                  onExcludeAppliedChange(v);
                }}
                className="cursor-pointer animate-in"
              />
              <span className="text-xs font-semibold text-slate-600">Exclude applied</span>
            </label>
          )}

          {!dbOnly && <div className="h-4 w-px bg-slate-200" />}

          {/* DB-only toggle switch */}
          {fileType != FILE_TYPES.partial_update && brandName && !hideDbOnly && (<label className="flex items-center gap-2 cursor-pointer select-none">
            <Switch
              checked={dbOnly}
              disabled={saving || applyingSelected || loading}
              onCheckedChange={(v) => {
                if (changes.size > 0) { toast.error("You have unsaved changes. Please save or discard them before changing filters."); return; }
                if (v) {
                  const allDone = records.length > 0 && records.every((r) => {
                    const s = (r.ReviewStatus ?? "").toLowerCase();
                    return s === "applied" || s === "rejected";
                  });
                  if (!allDone) {
                    setDbOnlyWarningOpen(true); // Show warning modal only if any record is pending
                  } else {
                    onDbOnlyChange(true);
                  }
                } else {
                  onDbOnlyChange(false);
                }
              }}
              className="data-[state=checked]:bg-amber-500 cursor-pointer"
            />
            <span className="text-xs font-semibold text-amber-700">DB-only</span>
          </label>)}

        </div>
      </div>

      <div className="flex flex-col border border-slate-200/80 rounded-lg overflow-hidden bg-white shadow-[0_2px_8px_-3px_rgba(0,0,0,0.05)]">
        {!loading && total > 0 && (
          <div className="flex flex-wrap items-center justify-between px-4 py-2 bg-slate-50/60 border-b border-slate-200/80 text-[11px] text-slate-500 shrink-0 gap-2 min-h-[42px]">
            <div className="flex items-center gap-3 flex-wrap">
              <span className="text-xs font-medium text-slate-700">
                Showing {records.length} of {total} records
              </span>

              {/* Integrated Bulk Outcome Toolbar */}
              {selectedRowIds.size > 0 && selectedDbOnlyIds.size === 0 && (
                <div className="flex items-center gap-2 bg-slate-100/90 dark:bg-slate-800/80 border border-slate-200 dark:border-slate-700 rounded-lg px-2.5 py-1 text-xs animate-in fade-in slide-in-from-left-1 duration-150">
                  <span className="font-semibold text-slate-800 dark:text-slate-200 flex items-center gap-1.5 shrink-0">
                    <span className="inline-flex items-center justify-center h-4.5 min-w-[18px] px-1.5 rounded-full bg-slate-800 dark:bg-slate-200 text-slate-50 dark:text-slate-900 text-[10px] font-bold">
                      {selectedRowIds.size}
                    </span>
                    {selectedRowIds.size > 1 ? "rows" : "row"} selected
                  </span>

                  {(fileType === FILE_TYPES.unit_address || fileType === FILE_TYPES.hq_address) && (
                    <>
                      <span className="text-slate-300 dark:text-slate-600">|</span>
                      <span className="font-medium text-slate-700 dark:text-slate-300 shrink-0">Bulk outcome:</span>
                      <select
                        value={bulkOutcome}
                        disabled={saving || applyingSelected || loading}
                        onChange={(e) => setBulkOutcome(e.target.value)}
                        className="h-7 text-xs border border-slate-300 dark:border-slate-600 rounded-md px-2 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 font-medium focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-50 cursor-pointer shadow-2xs"
                      >
                        <option value="">— select —</option>
                        {(fileType === FILE_TYPES.hq_address
                          ? [OUTCOMES.hq_existing_address, OUTCOMES.hq_new_address, OUTCOMES.review]
                          : (OUTCOME_FILTER_OPTIONS[FILE_TYPES.unit_address] ?? []).filter(o => o.value !== "all" && o.value !== OUTCOMES.db_only).map(o => o.value)
                        ).map((v) => (
                          <option key={v} value={v}>{OUTCOME_LABEL[v]?.label ?? v}</option>
                        ))}
                      </select>
                      <Button
                        size="sm"
                        variant="secondary"
                        className="h-7 text-xs px-3 font-medium cursor-pointer disabled:opacity-50"
                        disabled={!bulkOutcome || saving || applyingSelected || loading}
                        onClick={handleBulkApply}
                        title="Update outcome for selected rows"
                      >
                        Update
                      </Button>
                    </>
                  )}

                  <span className="text-slate-300 dark:text-slate-600">|</span>
                  <span className="font-medium text-slate-700 dark:text-slate-300 shrink-0">Bulk status:</span>
                  <select
                    value={bulkStatus}
                    disabled={saving || applyingSelected || loading}
                    onChange={(e) => setBulkStatus(e.target.value)}
                    className="h-7 text-xs border border-slate-300 dark:border-slate-600 rounded-md px-2 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 font-medium focus:outline-none focus:ring-1 focus:ring-primary disabled:opacity-50 cursor-pointer shadow-2xs"
                  >
                    <option value="">— select —</option>
                    {REVIEW_OPTIONS.map((v) => (
                      <option key={v} value={v}>{v.charAt(0).toUpperCase() + v.slice(1)}</option>
                    ))}
                  </select>
                  <Button
                    size="sm"
                    variant="secondary"
                    className="h-7 text-xs px-3 font-medium cursor-pointer disabled:opacity-50"
                    disabled={!bulkStatus || saving || applyingSelected || loading}
                    onClick={handleBulkStatusApply}
                    title="Update status for selected rows"
                  >
                    Update
                  </Button>

                  {selectedApprovedCount > 0 && (
                    <>
                      <span className="text-slate-300 dark:text-slate-600">|</span>
                      <Button
                        size="sm"
                        onClick={handleApplySelectedClick}
                        disabled={applyingSelected || loading || saving}
                        className="h-7 text-xs px-3 gap-1.5 bg-primary hover:bg-primary/90 text-primary-foreground font-medium cursor-pointer shadow-2xs"
                        title="Apply selected approved records to database"
                      >
                        {applyingSelected ? <Loader2 className="size-3 animate-spin" /> : <Upload className="size-3" />}
                        Apply Selected ({selectedApprovedCount})
                      </Button>
                    </>
                  )}

                  <span className="text-slate-300 dark:text-slate-600">|</span>
                  <button
                    disabled={saving || applyingSelected || loading}
                    className="text-xs text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200 font-medium underline cursor-pointer ml-0.5 disabled:opacity-50 shrink-0"
                    onClick={() => { gridRef.current?.api?.deselectAll(); setBulkOutcome(""); setBulkStatus(""); }}
                  >
                    Clear selection
                  </button>
                </div>
              )}

              {/* Integrated DB Only Delete Toolbar */}
              {selectedDbOnlyIds.size > 0 && (
                <div className="flex items-center gap-2 bg-slate-100/90 dark:bg-slate-800/80 border border-slate-200 dark:border-slate-700 rounded-lg px-2.5 py-1 text-xs animate-in fade-in slide-in-from-left-1 duration-150">
                  <span className="font-semibold text-slate-800 dark:text-slate-200 flex items-center gap-1.5 shrink-0">
                    <span className="inline-flex items-center justify-center h-4.5 min-w-[18px] px-1.5 rounded-full bg-slate-800 dark:bg-slate-200 text-slate-50 dark:text-slate-900 text-[10px] font-bold">
                      {selectedDbOnlyIds.size}
                    </span>
                    DB {selectedDbOnlyIds.size > 1 ? "rows" : "row"} selected
                  </span>
                  <span className="text-slate-300 dark:text-slate-600">|</span>
                  <Button
                    size="sm"
                    variant="destructive"
                    className="h-7 text-xs px-3 font-medium cursor-pointer disabled:opacity-50"
                    disabled={deletingDb || saving || applyingSelected || loading}
                    onClick={() => setDeleteDbConfirmOpen(true)}
                  >
                    Delete Selected DB Record(s)
                  </Button>
                  <span className="text-slate-300 dark:text-slate-600">|</span>
                  <button
                    disabled={saving || applyingSelected || loading}
                    className="text-xs text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200 font-medium underline cursor-pointer ml-0.5 disabled:opacity-50 shrink-0"
                    onClick={() => { gridRef.current?.api?.deselectAll(); }}
                  >
                    Clear selection
                  </button>
                </div>
              )}

              {sortField && (
                <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-md text-[11px] font-medium bg-violet-50 text-violet-700 border border-violet-200 animate-in fade-in">
                  <span className="font-semibold text-violet-900">Active Sort:</span>
                  <code className="text-[10px] font-mono bg-white px-1 py-0.5 rounded border border-violet-200">{sortField}</code>
                  <button
                    type="button"
                    onClick={() => onSortRequested?.(null, null)}
                    className="ml-1 text-violet-500 hover:text-violet-900 cursor-pointer font-bold"
                    title="Clear sorting"
                  >
                    ×
                  </button>
                </span>
              )}
            </div>
            <div className="flex items-center gap-1">

              <Button
                variant="outline"
                size="sm"
                className="h-7 text-xs px-2 hover:bg-muted/50 active:scale-95 transition-all cursor-pointer"
                onClick={() => onPageChange(1)}
                disabled={page === 1}
              >
                «
              </Button>
              <Button
                variant="outline"
                size="sm"
                className="h-7 text-xs px-2 hover:bg-muted/50 active:scale-95 transition-all cursor-pointer"
                onClick={() => onPageChange(page - 1)}
                disabled={page === 1}
              >
                ‹
              </Button>
              <span className="text-xs px-2 text-muted-foreground">Page {page} of {totalPages}</span>
              <Button
                variant="outline"
                size="sm"
                className="h-7 text-xs px-2 hover:bg-muted/50 active:scale-95 transition-all cursor-pointer"
                onClick={() => onPageChange(page + 1)}
                disabled={page === totalPages}
              >
                ›
              </Button>
              <Button
                variant="outline"
                size="sm"
                className="h-7 text-xs px-2 hover:bg-muted/50 active:scale-95 transition-all cursor-pointer"
                onClick={() => onPageChange(totalPages)}
                disabled={page === totalPages}
              >
                »
              </Button>
              {/* Divider */}
              <div className="h-5 w-px ms-2 bg-border hidden sm:block" />
              {/* Toolbar */}
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 flex-wrap">
                  {changedCount > 0 && (
                    <span className="text-xs font-semibold text-amber-700 bg-amber-50 border border-amber-200 px-2.5 py-1 rounded-full">
                      {changedCount} unsaved
                    </span>
                  )}
                  {saveSuccess && (
                    <span className="text-xs font-semibold text-green-700 bg-green-50 border border-green-200 px-2.5 py-1 rounded-full">
                      Saved
                    </span>
                  )}
                  {saveError && (
                    <span className="text-xs text-red-600 flex items-center gap-1">
                      <AlertCircle className="size-3.5 shrink-0" />{saveError}
                    </span>
                  )}
                </div>
                <div className="flex gap-2">
                  <div className="relative" ref={colPanelRef}>
                    <Button
                      variant="outline"
                      size="sm"
                      className="h-8 text-xs gap-1.5 px-3 border-border hover:bg-muted/50 cursor-pointer transition-all active:scale-95"
                      onClick={() => setShowColPanel((v) => !v)}
                    >
                      <Columns2 className="size-3.5 text-muted-foreground" />
                      <span>Columns</span>
                    </Button>
                    {showColPanel && (
                      <div className="absolute right-0 top-9.5 z-50 w-72 rounded-xl border border-border/50 bg-white/85 backdrop-blur-md shadow-lg p-3 animate-in fade-in slide-in-from-top-2 duration-150">
                        <div className="relative mb-2.5">
                          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 size-3.5 text-muted-foreground" />
                          <input
                            type="search"
                            value={colSearch}
                            onChange={(e) => setColSearch(e.target.value)}
                            placeholder="Filter columns..."
                            className="w-full pl-8 pr-3 py-1.5 border border-border rounded-lg text-xs bg-muted/25 focus:bg-white focus:outline-none focus:ring-1 focus:ring-primary transition-all"
                          />
                        </div>
                        <div className="max-h-60 overflow-y-auto pr-1 space-y-0.5 custom-scrollbar">
                          {filteredChooserColumns.map(({ field, header }) => (
                            <label
                              key={field}
                              className="flex items-center gap-2.5 px-2.5 py-1.5 rounded-lg hover:bg-muted/50 cursor-pointer text-xs font-medium text-foreground select-none transition-colors"
                            >
                              <input
                                type="checkbox"
                                checked={!hiddenCols.has(field)}
                                onChange={() => toggleColVisibility(field)}
                                className="h-3.5 w-3.5 accent-primary rounded border-border cursor-pointer"
                              />
                              <span className="truncate">{header || field}</span>
                            </label>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                  {changedCount > 0 && (
                    <Button variant="outline" size="sm" onClick={handleDiscard} disabled={saving || loading || applyingSelected} className="h-7 text-xs gap-1">
                      <RotateCcw className="size-3" /> Discard
                    </Button>
                  )}
                  <Button size="sm" onClick={handleSave} disabled={changedCount === 0 || saving || loading || applyingSelected} className="h-7 text-xs gap-1 bg-primary hover:bg-primary/90 text-primary-foreground">
                    {saving ? <Loader2 className="size-3 animate-spin" /> : <Save className="size-3" />}
                    Save{changedCount > 0 ? ` (${changedCount})` : ""}
                  </Button>
                </div>
              </div>
            </div>
          </div>
        )}

        {/* Grid: Stays mounted so sorting state isn't reset. If loading is true, we feed it skeleton rows */}
        <div style={{ height: 560, width: "100%" }} className="relative bg-white [&_.ag-root-wrapper]:border-0 [&_.ag-root-wrapper]:shadow-none [&_.ag-root-wrapper]:rounded-none">
          {loading && (
            <div className="absolute top-0 left-0 right-0 h-0.5 z-10 bg-primary/30">
              <div className="h-full bg-primary animate-pulse" />
            </div>
          )}
          <AgGridReact<RowData>
            key={gridKey}
            ref={gridRef}
            rowData={loading ? skeletonRows : rowData}
            columnDefs={colDefs}
            defaultColDef={defaultColDef}
            theme={customTheme}
            suppressDragLeaveHidesColumns={true}
            getRowId={(p: GetRowIdParams<RowData>) => p.data._key}
            getRowStyle={getRowStyle}
            getRowClass={getRowClass}
            getRowHeight={getRowHeight}
            onCellValueChanged={onCellValueChanged}
            onSelectionChanged={onSelectionChanged}
            onBodyScroll={onBodyScroll}
            onGridReady={onGridReady}
            onFirstDataRendered={applySavedColumnState}
            onRowDataUpdated={applySavedColumnState}
            onDragStopped={saveCurrentColumnState}
            onColumnVisible={saveCurrentColumnState}
            onColumnMoved={saveCurrentColumnState}
            onColumnResized={saveCurrentColumnState}
            onSortChanged={onSortChanged}
            onCellClicked={(event) => {
              const field = event.colDef.field;
              if (fileType !== FILE_TYPES.partial_update && field && CONTACT_FIELDS.includes(field) && event.data && !event.data._isLoading && event.data._isIncoming && !event.data._isDbOnly && event.data._reviewStatus !== "applied") {
                handleOpenContactsModal(event.data._id);
              }
            }}
            rowSelection={{
              mode: "multiRow",
              isRowSelectable: (node) => (!!(node.data?._isIncoming) || !!(node.data?._isDbOnly)) && node.data?._reviewStatus !== "applied",
              checkboxes: (node) => (!!(node.data?._isIncoming) || !!(node.data?._isDbOnly)) && node.data?._reviewStatus !== "applied",
              hideDisabledCheckboxes: true,
              selectAll: "currentPage",
            }}
            selectionColumnDef={{
              width: 45,
              minWidth: 45,
              pinned: undefined,
            }}
            enableCellTextSelection={true}
            stopEditingWhenCellsLoseFocus={true}
            postSortRows={postSortRows}
            context={gridContext}
            autoSizeStrategy={{ type: "fitCellContents", skipHeader: true }}
          />
        </div>
      </div>

      {!loading && total > 0 && (
        <div className="flex items-center justify-between gap-2 px-1">
          <span className="text-xs text-muted-foreground">
            Showing {records.length} of {total} records
          </span>
          <div className="flex items-center gap-1">
            <Button
              variant="outline"
              size="sm"
              className="h-7 text-xs px-2 hover:bg-muted/50 active:scale-95 transition-all cursor-pointer"
              onClick={() => onPageChange(1)}
              disabled={page === 1}
            >
              «
            </Button>
            <Button
              variant="outline"
              size="sm"
              className="h-7 text-xs px-2 hover:bg-muted/50 active:scale-95 transition-all cursor-pointer"
              onClick={() => onPageChange(page - 1)}
              disabled={page === 1}
            >
              ‹
            </Button>
            <span className="text-xs px-2 text-muted-foreground">Page {page} of {totalPages}</span>
            <Button
              variant="outline"
              size="sm"
              className="h-7 text-xs px-2 hover:bg-muted/50 active:scale-95 transition-all cursor-pointer"
              onClick={() => onPageChange(page + 1)}
              disabled={page === totalPages}
            >
              ›
            </Button>
            <Button
              variant="outline"
              size="sm"
              className="h-7 text-xs px-2 hover:bg-muted/50 active:scale-95 transition-all cursor-pointer"
              onClick={() => onPageChange(totalPages)}
              disabled={page === totalPages}
            >
              »
            </Button>
          </div>
        </div>
      )}

      {/* Contact Manager Modal component */}
      <ContactEditorModal
        isOpen={contactsModalOpen}
        onOpenChange={setContactsModalOpen}
        recordId={activeRecordId}
        contacts={modalContacts}
        onSave={handleSaveChangesInModal}
      />
    </div>
  );
});

export default BrandRecordsGrid;