import React, { useEffect, useRef, useState } from "react";
import { useParams, useNavigate, useSearchParams } from "react-router";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import { Checkbox } from "../components/ui/checkbox";
import { Switch } from "../components/ui/switch";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "../components/ui/select";
import { ArrowLeft, Building2, Search, Upload, AlertCircle, TriangleAlert, FileSpreadsheet, SlidersHorizontal, Check, ChevronsUpDown, X } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "../components/ui/popover";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "../components/ui/command";
import { cn } from "../components/ui/utils";
import { brandService } from "../services/brandService";
import { importService } from "../services/importService";
import { useImportJobStore } from "../store/uiStore";
import { BrandResponse, RecordResponse, MatchType, Outcome } from "../types";
import BrandRecordsGrid, { BrandRecordsGridRef } from "../components/projects/BrandRecordsGrid";
import { ScoreFilterPopover, ScoreFilterFields, encodeScoreFilters, type ScoreFilter } from "../components/projects/ScoreFilters";
import { toast } from "sonner";
import {
  REVIEW_FILTER_OPTIONS, MATCH_FILTER_OPTIONS, OUTCOME_FILTER_OPTIONS, SUB_TYPE_LABEL, PARTIAL_SUBTYPE_FILTER_OPTIONS,
  SEARCH_FIELDS_BY_FILE_TYPE, SEARCH_FIELDS_BY_SUB_TYPE, MATCH_TYPE_APPLY_OPTIONS, OUTCOMES, FILE_TYPES, FILE_TYPE_LABEL
} from "../constants/records";

const PAGE_SIZE = 100;

export default function BrandRecordsPage() {
  const { brandName } = useParams<{ brandName: string }>();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const decoded = decodeURIComponent(brandName ?? "");
  const fileType = searchParams.get("fileType") ?? undefined;

  const gridRef = useRef<BrandRecordsGridRef>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const requestCountRef = useRef(0);

  // Global keyboard shortcut to focus search input (Cmd/Ctrl + K)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const [brand, setBrand] = useState<BrandResponse | null>(null);
  const [records, setRecords] = useState<RecordResponse[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadingBrand, setLoadingBrand] = useState(true);

  const [reviewFilters, setReviewFilters] = useState<string[]>([]);
  const [matchFilters, setMatchFilters] = useState<string[]>([]);
  const [outcomeFilters, setOutcomeFilters] = useState<string[]>([]);
  const [scoreFilters, setScoreFilters] = useState<ScoreFilter[]>([]);
  const [isDbOnlyFilter, setIsDbOnlyFilter] = useState(false);
  const [subTypeFilter, setSubTypeFilter] = useState("phone_by_address");
  const [excludeApproved, setExcludeApproved] = useState(false);
  const [excludeApplied, setExcludeApplied] = useState(false);
  const [sortField, setSortField] = useState<string | null>(null);
  const [sortDir, setSortDir] = useState<"asc" | "desc" | null>(null);
  const [search, setSearch] = useState("");
  const [searchField, setSearchField] = useState("company_name");
  const [page, setPage] = useState(1);
  const [hasUnsavedChanges, setHasUnsavedChanges] = useState(false);

  const { setImportJob } = useImportJobStore();
  const lastJobCompletedAt = useImportJobStore((s) => s.lastJobCompletedAt);
  const [applyConfirmOpen, setApplyConfirmOpen] = useState(false);
  const [applyFinalConfirmOpen, setApplyFinalConfirmOpen] = useState(false);
  const [completeConfirmOpen, setCompleteConfirmOpen] = useState(false);
  const [completingBrand, setCompletingBrand] = useState(false);
  const [applyOption, setApplyOption] = useState<"all" | "filtered">("all");
  const [selectedOutcomes, setSelectedOutcomes] = useState<string[]>([]);
  const [selectedMatchTypes, setSelectedMatchTypes] = useState<string[]>([]);
  const [selectedScoreFilters, setSelectedScoreFilters] = useState<ScoreFilter[]>([]);
  const [scoreMatchCount, setScoreMatchCount] = useState<number | null>(null);
  const [outcomeStats, setOutcomeStats] = useState<{ Outcome: string; MatchType: string; ReviewStatus: string; Count: number }[]>([]);

  const handleMarkComplete = async () => {
    setCompletingBrand(true);
    try {
      const res = await brandService.completeBrand(decoded, fileType);
      toast.success(`Marked ${res.CompletedCount} applied record(s) as Completed.`);
      setCompleteConfirmOpen(false);
      fetchRecords(1);
      brandService.getBrand(decoded, fileType).then(setBrand).catch(() => { });
    } catch (err: any) {
      toast.error(err.response?.data?.detail || "Failed to mark brand as completed.");
    } finally {
      setCompletingBrand(false);
    }
  };

  const [projectsList, setProjectsList] = useState<any[]>([]);
  const [selectedProjectKey, setSelectedProjectKey] = useState<string>("all");
  const [projectComboOpen, setProjectComboOpen] = useState(false);

  const [reportLoading, setReportLoading] = useState(false);
  const [reportError, setReportError] = useState<string | null>(null);


  const searchTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Compute search field options based on fileType and subType (for partial-update)
  const searchFields =
    fileType === FILE_TYPES.partial_update
      ? (SEARCH_FIELDS_BY_SUB_TYPE[subTypeFilter] ?? SEARCH_FIELDS_BY_FILE_TYPE[FILE_TYPES.partial_update])
      : (SEARCH_FIELDS_BY_FILE_TYPE[fileType ?? FILE_TYPES.unit_address] ?? SEARCH_FIELDS_BY_FILE_TYPE[FILE_TYPES.unit_address]);

  // Reset searchField when the available options change
  useEffect(() => {
    if (!searchFields.find(f => f.value === searchField)) {
      setSearchField(searchFields[0]?.value ?? "company_name");
    }
  }, [fileType, subTypeFilter]); // eslint-disable-line react-hooks/exhaustive-deps

  const fetchRecords = (p: number, overrides: Record<string, any> = {}) => {
    if (!decoded) return;
    const params: any = { skip: (p - 1) * PAGE_SIZE, limit: PAGE_SIZE };
    if (fileType) params.file_type = fileType;
    if (excludeApproved) params.exclude_approved = true;
    if (excludeApplied) params.exclude_applied = true;
    if (sortField) params.sort_by = sortField;
    if (sortDir) params.sort_dir = sortDir;
    if (reviewFilters.length > 0) params.review_status = reviewFilters.join(",");
    if (matchFilters.length > 0) params.match_type = matchFilters.join(",");
    if (scoreFilters.length > 0 && !isDbOnlyFilter) params.score_filters = encodeScoreFilters(scoreFilters).join(",");
    if (isDbOnlyFilter) {
      params.db_only = true;
    } else if (outcomeFilters.length > 0) {
      params.outcome = outcomeFilters.join(",");
    }
    if (fileType === FILE_TYPES.partial_update && subTypeFilter !== "all") params.sub_type = subTypeFilter;
    if (selectedProjectKey !== "all") params.project_id = selectedProjectKey;
    const trimmedSearch = search.trim();

    if (trimmedSearch && trimmedSearch.length >= 3) params.search = trimmedSearch;
    if (trimmedSearch && trimmedSearch.length >= 3) params.search_field = searchField;

    Object.assign(params, overrides);

    requestCountRef.current += 1;
    const currentRequestId = requestCountRef.current;

    setLoading(true);
    brandService.getBrandRecords(decoded, params)
      .then((r) => {
        if (currentRequestId !== requestCountRef.current) return;
        setRecords(r.Items ?? []);
        setTotal(r.Total ?? 0);
      })
      .catch((err: any) => {
        if (currentRequestId !== requestCountRef.current) return;
        const detail = err?.response?.data?.detail;
        const msg = typeof detail === "string" ? detail : err?.message || "Failed to load records";
        toast.error(msg);
        if (typeof msg === "string" && (msg.includes("db_only") || msg.includes("Project filter"))) {
          setOutcomeFilter("all");
          setSelectedProjectKey("all");
        }
        setRecords([]);
      })
      .finally(() => {
        if (currentRequestId !== requestCountRef.current) return;
        setLoading(false);
      });
  };

  const handleEnterSearch = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key !== "Enter") return;
    if (hasUnsavedChanges) {
      toast.error("You have unsaved changes. Please save or discard them before changing filters.");
      return;
    }
    const v = (e.currentTarget as HTMLInputElement).value;
    const trimmed = v.trim();
    if (trimmed.length > 0 && trimmed.length < 3) {
      return;
    }
    if (searchTimer.current) clearTimeout(searchTimer.current);
    setPage(1);
    const overrides: any = { skip: 0 };
    if (trimmed && trimmed.length >= 3) { overrides.search = trimmed; overrides.search_field = searchField; }
    else { overrides.search = undefined; delete overrides.search_field; }
    fetchRecords(1, overrides);
  };

  // Load brand summary once
  useEffect(() => {
    if (!decoded) return;
    brandService.getBrand(decoded, fileType)
      .then(setBrand)
      .catch(() => setBrand(null))
      .finally(() => setLoadingBrand(false));
  }, [decoded, fileType]);

  // Load projects list for the brand
  useEffect(() => {
    if (!decoded) return;
    brandService.getBrandProjects(decoded, fileType)
      .then(setProjectsList)
      .catch(() => setProjectsList([]));
  }, [decoded, fileType, lastJobCompletedAt]);

  // Reset project filter when brand or fileType changes
  useEffect(() => {
    setSelectedProjectKey("all");
  }, [decoded, fileType]);


  const totalPages = Math.ceil(total / PAGE_SIZE) || 1;

  // Load records whenever filters or page change
  useEffect(() => {
    fetchRecords(page);
  }, [decoded, fileType, reviewFilters, matchFilters, outcomeFilters, scoreFilters, isDbOnlyFilter, subTypeFilter, page, excludeApproved, excludeApplied, sortField, sortDir, selectedProjectKey]); // eslint-disable-line react-hooks/exhaustive-deps


  // Re-fetch when any background job completes
  useEffect(() => {
    if (!lastJobCompletedAt || !decoded) return;
    brandService.getBrand(decoded, fileType).then(setBrand).catch(() => { });
    fetchRecords(page);
  }, [lastJobCompletedAt]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (applyConfirmOpen && decoded) {
      brandService.getBrandOutcomeStats(decoded, fileType ?? undefined)
        .then(setOutcomeStats)
        .catch(() => setOutcomeStats([]));
    }
  }, [applyConfirmOpen, decoded, fileType]);

  useEffect(() => {
    if (!hasUnsavedChanges) return;
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "You have unsaved changes. Are you sure you want to leave?";
      return e.returnValue;
    };
    window.addEventListener("beforeunload", handleBeforeUnload);
    return () => window.removeEventListener("beforeunload", handleBeforeUnload);
  }, [hasUnsavedChanges]);

  useEffect(() => {
    if (!applyConfirmOpen || applyOption !== "filtered" || selectedScoreFilters.length === 0 || !decoded) {
      setScoreMatchCount(null);
      return;
    }
    let cancelled = false;
    brandService.getBrandRecords(decoded, {
      file_type: fileType ?? undefined,
      review_status: "approved",
      ...(selectedOutcomes.length > 0 ? { outcome: selectedOutcomes.join(",") } : {}),
      ...(selectedMatchTypes.length > 0 ? { match_type: selectedMatchTypes.join(",") } : {}),
      score_filters: encodeScoreFilters(selectedScoreFilters).join(","),
      skip: 0, limit: 1,
    })
      .then((r) => { if (!cancelled) setScoreMatchCount(r.Total); })
      .catch(() => { if (!cancelled) setScoreMatchCount(0); });
    return () => { cancelled = true; };
  }, [applyConfirmOpen, applyOption, decoded, fileType, selectedOutcomes, selectedMatchTypes, selectedScoreFilters]);

  const totalApproved = brand?.ApprovedCount ?? 0;

  const noFiltersSelected = selectedOutcomes.length === 0 && selectedMatchTypes.length === 0 && selectedScoreFilters.length === 0;

  const brandReadyToApply = applyOption === "all"
    ? totalApproved
    : noFiltersSelected
      ? 0
      : selectedScoreFilters.length > 0
        ? (scoreMatchCount ?? 0)
        : outcomeStats
        .filter(s =>
          s.ReviewStatus === "approved" &&
          (
            selectedOutcomes.length === 0 ||
            selectedOutcomes.includes(s.Outcome)
          ) &&
          (selectedMatchTypes.length === 0 || selectedMatchTypes.includes(s.MatchType))
        )
        .reduce((sum, s) => sum + s.Count, 0);

  const brandUnselectedApproved = applyOption === "all" ? 0 : totalApproved - brandReadyToApply;

  const brandWillBeSkipped = (brand?.NeedReview ?? 0) + brandUnselectedApproved;

  const handleSortRequested = (field: string | null, dir: "asc" | "desc" | null) => {
    if (hasUnsavedChanges) {
      toast.error("You have unsaved changes. Please save or discard them before changing sorting.");
      return;
    }
    if (sortField === field && sortDir === dir) return;
    setPage(1);
    setSortField(field);
    setSortDir(dir);
  };

  const updateSearchKey = (v: string) => {
    if (hasUnsavedChanges) {
      toast.error("You have unsaved changes. Please save or discard them before changing filters.");
      return;
    }
    setSearch(v);
  };

  const handleSearch = (v: string) => {
    if (hasUnsavedChanges) {
      toast.error("You have unsaved changes. Please save or discard them before changing filters.");
      return;
    }
    setSearch(v);
    const trimmed = v.trim();
    if (searchTimer.current) clearTimeout(searchTimer.current);
    if (trimmed.length >= 3 || trimmed.length === 0) {
      searchTimer.current = setTimeout(() => {
        setPage(1);
        const overrides: any = { skip: 0 };
        if (trimmed) {
          overrides.search = trimmed;
          overrides.search_field = searchField;
        } else {
          overrides.search = undefined;
          delete overrides.search_field;
        }
        fetchRecords(1, overrides);
      }, 500);
    }
  };

  const handleApplyConfirmed = async () => {
    setApplyConfirmOpen(false);
    await handleApply();
  };

  const handleDownloadReport = async () => {
    if (hasUnsavedChanges) {
      toast.error("You have unsaved changes. Please save or discard them first.");
      return;
    }
    setReportLoading(true);
    setReportError(null);
    try {
      await brandService.downloadReport(decoded, fileType);
      toast.success("Report downloaded");
    } catch {
      setReportError("Failed to generate report. Please try again.");
      toast.error("Failed to generate report. Please try again.");
    } finally {
      setReportLoading(false);
    }
  };

  const handleBack = () => {
    if (hasUnsavedChanges) {
      toast.error("You have unsaved changes. Please save or discard them before leaving.");
      return;
    }
    navigate(-1);
  };

  const checkUnsavedChanges = (action: () => void) => {
    if (hasUnsavedChanges) {
      toast.error("You have unsaved changes. Please save or discard them before leaving this view or changing filters.");
      return;
    }
    action();
  };

  const hasActiveFilters =
    reviewFilters.length > 0 || matchFilters.length > 0 || outcomeFilters.length > 0 || scoreFilters.length > 0 ||
    isDbOnlyFilter || excludeApproved || excludeApplied || search.trim() !== "" || selectedProjectKey !== "all";

  const handleClearAllFilters = () => checkUnsavedChanges(() => {
    if (searchTimer.current) clearTimeout(searchTimer.current);
    setReviewFilters([]);
    setMatchFilters([]);
    setOutcomeFilters([]);
    setScoreFilters([]);
    setIsDbOnlyFilter(false);
    setExcludeApproved(false);
    setExcludeApplied(false);
    setSearch("");
    setSelectedProjectKey("all");
    setPage(1);
  });

  const handleFilterChange = (setter: (v: any) => void) => (val: any) => {
    if (hasUnsavedChanges) {
      toast.error("You have unsaved changes. Please save or discard them before changing filters.");
      return;
    }
    setPage(1);
    setter(val);
  };

  const handleApply = async () => {
    if (hasUnsavedChanges) {
      toast.error("You have unsaved changes. Please save or discard them first.");
      return;
    }
    if (applyOption === "filtered" && selectedOutcomes.length === 0 && selectedMatchTypes.length === 0 && selectedScoreFilters.length === 0) {
      toast.error("Please select at least one outcome, match type or score filter to apply.");
      return;
    }
    try {
      const payload = applyOption === "filtered"
        ? {
          ...(selectedOutcomes.length > 0 ? { Outcomes: selectedOutcomes } : {}),
          ...(selectedMatchTypes.length > 0 ? { MatchTypes: selectedMatchTypes } : {}),
          ...(selectedScoreFilters.length > 0 ? { ScoreFilters: encodeScoreFilters(selectedScoreFilters) } : {}),
        }
        : undefined;
      const res = await importService.applyBrand(decoded, fileType, payload);
      setImportJob({
        taskId: res.TaskId,
        projectId: decoded,
        fileName: decoded,
        taskType: "apply_brand",
        brandName: decoded,
        status: "processing",
        progress: null,
      });
      toast.success("Apply job queued");
    } catch (err: any) {
      toast.error("Failed to queue apply job");
    }
  };

  const OUTCOME_CHECKBOXES: Record<string, { value: string; label: string }[]> = {
    [FILE_TYPES.unit_address]: [
      { value: OUTCOMES.existing_unit_existing_franchisee, label: "Existing Unit & Existing Franchisee" },
      { value: OUTCOMES.new_unit_new_franchisee, label: "New Unit & New Franchisee" },
      { value: OUTCOMES.new_unit_existing_franchisee, label: "New Unit & Existing Franchisee" },
      { value: OUTCOMES.existing_unit_new_franchisee, label: "Existing Unit – New Franchisee" },
      { value: OUTCOMES.existing_unit_transfer_franchisee, label: "Existing Unit – Transfer Franchisee" },
    ],
    [FILE_TYPES.hq_address]: [
      { value: OUTCOMES.hq_existing_address, label: "HQ Existing Address" },
      { value: OUTCOMES.hq_new_address, label: "HQ New Address" },
    ],
    [FILE_TYPES.partial_update]: [
      { value: OUTCOMES.updated_phone, label: "Update Phone" },
      { value: OUTCOMES.updated_contact, label: "Update Contact" },
      { value: OUTCOMES.existing_contact_updated, label: "Update Existing Contact" },
      { value: OUTCOMES.new_contact, label: "New Contact" },
    ],
  };

  return (
    <div className="p-4 lg:p-8 space-y-6">
      {/* Unsaved changes banner */}
      {hasUnsavedChanges && (
        <div className="sticky top-0 z-40 flex items-center gap-3 px-4 py-2.5 rounded-lg bg-amber-50 border border-amber-300 shadow-sm text-amber-800 text-sm font-medium">
          <AlertCircle className="size-4 shrink-0 text-amber-500" />
          <span>You have <strong>unsaved changes</strong>. Please save or discard them before refreshing, navigating away, or changing filters.</span>
        </div>
      )}
      {/* Back + heading */}
      <div>
        <Button variant="ghost" onClick={handleBack} className="gap-2 mb-3 -ml-2">
          <ArrowLeft className="size-4" /> Back to Brands
        </Button>
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="size-10 rounded-lg bg-blue-50 flex items-center justify-center">
              <Building2 className="size-5 text-blue-600" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-2xl font-bold text-foreground">{decoded}</h1>
                {brand?.Fruns && (
                  <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-blue-100 text-blue-700 text-md font-semibold tracking-wide">
                    (FRUNS {brand.Fruns})
                  </span>
                )}
                {fileType && (
                  <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-slate-100 text-slate-600 text-xs font-medium tracking-wide">
                    {FILE_TYPE_LABEL[fileType] ?? fileType}
                  </span>
                )}
              </div>
              {!loadingBrand && brand && (
                <p className="text-sm text-muted-foreground">
                  {brand.TotalRows.toLocaleString()} rows · {brand.ImportCount} import{brand.ImportCount !== 1 ? "s" : ""}
                </p>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              onClick={handleDownloadReport}
              disabled={reportLoading}
              className="gap-1.5 h-9 text-xs shrink-0"
            >
              {reportLoading
                ? <><span className="size-3.5 border-2 border-current/30 border-t-current rounded-full animate-spin inline-block" /> Generating…</>
                : <><FileSpreadsheet className="size-3.5" /> Download Report</>}
            </Button>
            <Button
              size="sm"
              disabled={records.length === 0}
              onClick={() => {
                if (hasUnsavedChanges) {
                  toast.error("You have unsaved changes. Please save or discard them first.");
                  return;
                }
                setSelectedOutcomes(outcomeFilters);
                setSelectedMatchTypes(matchFilters);
                setSelectedScoreFilters(scoreFilters);
                setApplyOption("filtered");
                setApplyConfirmOpen(true);
              }}
              className="gap-1.5 bg-primary hover:bg-primary/90 text-white h-9 text-xs shrink-0"
            >
              <Upload className="size-3.5" />
              Apply to DB
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={(brand?.PendingCount ?? 0) > 0 || (brand?.ApprovedCount ?? 0) > 0}
              title={
                ((brand?.PendingCount ?? 0) > 0 || (brand?.ApprovedCount ?? 0) > 0)
                  ? `Cannot mark complete: All records must be Applied, Rejected, or Skipped first (${brand?.ApprovedCount ?? 0} approved, ${brand?.PendingCount ?? 0} pending)`
                  : ""
              }
              onClick={() => {
                if ((brand?.PendingCount ?? 0) > 0 || (brand?.ApprovedCount ?? 0) > 0) {
                  toast.error(`Cannot complete brand: All records must be Applied, Rejected, or Skipped first.`);
                  return;
                }
                if (hasUnsavedChanges) {
                  toast.error("You have unsaved changes. Please save or discard them first.");
                  return;
                }
                setCompleteConfirmOpen(true);
              }}
              className="gap-1.5 border-emerald-600 text-emerald-700 hover:bg-emerald-50 h-9 text-xs shrink-0 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Check className="size-3.5" />
              Mark as Archived
            </Button>
          </div>
        </div>
      </div>

      {/* Summary stat chips — clickable filters */}
      {!loadingBrand && brand && (() => {
        const isAllActive = reviewFilters.length === 0 && matchFilters.length === 0 && outcomeFilters.length === 0 && !isDbOnlyFilter;
        const chips: {
          label: string;
          value: number;
          cls: string;
          activeCls: string;
          messageHint: string;
          onClick: () => void;
          isActive: boolean;
        }[] = [
            {
              label: "Total",
              value: brand.TotalRows,
              cls: "bg-muted text-foreground hover:bg-muted/80",
              activeCls: "ring-2 ring-offset-1 ring-foreground/30",
              messageHint: "Total imported records",
              isActive: isAllActive,
              onClick: () => checkUnsavedChanges(() => { setPage(1); setMatchFilters([]); setReviewFilters([]); setOutcomeFilters([]); setIsDbOnlyFilter(false); }),
            },
            {
              label: "Pending",
              value: brand.PendingCount,
              cls: "bg-slate-100 text-slate-700 hover:bg-slate-200",
              activeCls: "ring-2 ring-offset-1 ring-slate-400",
              messageHint: "Pending review and action",
              isActive: reviewFilters.length === 1 && reviewFilters[0] === "pending",
              onClick: () => checkUnsavedChanges(() => { setPage(1); setReviewFilters(["pending"]); setMatchFilters([]); setOutcomeFilters([]); setIsDbOnlyFilter(false); }),
            },
            {
              label: "Approved",
              value: brand.ApprovedCount,
              cls: "bg-green-100 text-green-700 hover:bg-green-200",
              activeCls: "ring-2 ring-offset-1 ring-green-400",
              messageHint: "Approved automatically by system or manually by user",
              isActive: reviewFilters.length === 1 && reviewFilters[0] === "approved",
              onClick: () => checkUnsavedChanges(() => { setPage(1); setReviewFilters(["approved"]); setMatchFilters([]); setOutcomeFilters([]); setIsDbOnlyFilter(false); }),
            },
            {
              label: "Rejected",
              value: brand.RejectedCount,
              cls: "bg-red-100 text-red-600 hover:bg-red-200",
              activeCls: "ring-2 ring-offset-1 ring-red-400",
              messageHint: "Rejected manually or skipped due to system updates",
              isActive: reviewFilters.length === 1 && reviewFilters[0] === "rejected",
              onClick: () => checkUnsavedChanges(() => { setPage(1); setReviewFilters(["rejected"]); setMatchFilters([]); setOutcomeFilters([]); setIsDbOnlyFilter(false); }),
            },
            {
              label: "Applied",
              value: brand.AppliedCount ?? 0,
              cls: "bg-blue-100 text-blue-700 hover:bg-blue-200",
              activeCls: "ring-2 ring-offset-1 ring-blue-400",
              messageHint: "Successfully applied into live database",
              isActive: reviewFilters.length === 1 && reviewFilters[0] === "applied",
              onClick: () => checkUnsavedChanges(() => { setPage(1); setReviewFilters(["applied"]); setMatchFilters([]); setOutcomeFilters([]); setIsDbOnlyFilter(false); }),
            }
          ];
        return (
          <div className="flex flex-wrap gap-3">
            {chips.map((chip) => (
              <button
                key={chip.label}
                type="button"
                onClick={chip.onClick}
                title={chip.messageHint}
                className={`rounded-lg px-3 py-1.5 text-sm font-medium transition-all cursor-pointer ${chip.cls} ${chip.isActive ? chip.activeCls : ""}`}
              >
                {chip.value.toLocaleString()} {chip.label}
              </button>
            ))}
          </div>
        );
      })()}

      {/* Filters */}
      <div className="space-y-4">

        {/* Row 1 — Discovery: Search + optional Sub-type */}
        <div className="flex flex-wrap gap-3 items-center">

          {/* Fused Search Input */}
          <div className="flex items-center gap-2 px-3.5 h-10 bg-white border border-slate-200/80 rounded-md shadow-[0_2px_8px_-3px_rgba(0,0,0,0.05)] focus-within:ring-2 focus-within:ring-violet-500/20 focus-within:border-violet-500/80 transition-all flex-1 min-w-[320px] max-w-md">
            <Search className="size-4 text-violet-500 shrink-0" />

            {/* Column Selector */}
            <Select value={searchField} onValueChange={(v) => setSearchField(v)}>
              <SelectTrigger className="border-0 bg-transparent hover:bg-slate-50 text-xs text-slate-500 font-semibold px-2 py-1 rounded-lg flex items-center gap-1 focus:ring-0 focus:ring-offset-0 focus-visible:ring-0 focus-visible:ring-offset-0 h-auto w-auto focus:outline-none cursor-pointer shrink-0 [&_svg]:size-3">
                <SelectValue placeholder="Select Column" />
              </SelectTrigger>
              <SelectContent>
                {searchFields.map((o) => (
                  <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>
                ))}
              </SelectContent>
            </Select>

            <div className="h-4 w-px bg-slate-200 mx-1 shrink-0" />

            <input
              ref={searchInputRef}
              type="text"
              className="w-full text-sm border-0 bg-transparent placeholder-slate-400 focus:outline-none focus:ring-0 h-full pl-1 py-1 text-slate-700"
              placeholder="Search (min 3 chars)…"
              value={search}
              onChange={(e) => updateSearchKey(e.target.value)}
              onKeyDown={handleEnterSearch}
            />

            <kbd className="pointer-events-none inline-flex h-5 select-none items-center gap-0.5 rounded border border-slate-200 bg-slate-50 px-1.5 font-mono text-[10px] font-medium text-slate-400 opacity-100 shrink-0">
              <span>⌘</span>K
            </kbd>
          </div>

          {/* Sub-type filter (partial-update only) */}
          {fileType === FILE_TYPES.partial_update && !isDbOnlyFilter && (
            <Select value={subTypeFilter} onValueChange={handleFilterChange(setSubTypeFilter)}>
              <SelectTrigger className="w-auto h-10 rounded-md border border-slate-200/80 bg-white px-4 py-1.5 text-sm shadow-[0_2px_8px_-3px_rgba(0,0,0,0.05)] hover:bg-slate-50/80 transition-all flex items-center gap-2 cursor-pointer focus:ring-1 focus:ring-violet-500 focus:border-violet-500 focus-visible:ring-0 [&_svg]:size-3.5">
                <span className="text-slate-500 font-semibold text-xs">Sub-type</span>
                <span className="bg-indigo-50 text-indigo-700 px-2 py-0.5 rounded-full text-[11px] font-bold tracking-wide">
                  {PARTIAL_SUBTYPE_FILTER_OPTIONS.find(o => o.value === subTypeFilter)?.label ?? "All Sub-types"}
                </span>
              </SelectTrigger>
              <SelectContent>
                {PARTIAL_SUBTYPE_FILTER_OPTIONS.map((o) => (
                  <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}

          {/* Statuses dropdown pill */}
          {!isDbOnlyFilter && (
            <Popover>
              <PopoverTrigger asChild>
                <Button
                  variant="outline"
                  className="h-10 rounded-md border border-slate-200/80 bg-white px-4 py-1.5 text-sm shadow-[0_2px_8px_-3px_rgba(0,0,0,0.05)] hover:bg-slate-50/80 transition-all flex items-center gap-2 cursor-pointer focus:ring-1 focus:ring-violet-500 focus:border-violet-500 font-normal w-auto [&_svg]:size-3.5"
                >
                  <span className="text-slate-500 font-semibold text-xs">Statuses</span>
                  <span className="bg-gray-100 text-gray-700 px-2 py-0.5 rounded-full text-[11px] font-bold tracking-wide">
                    {reviewFilters.length === 0
                      ? "All"
                      : reviewFilters.length === 1
                        ? REVIEW_FILTER_OPTIONS.find((o) => o.value === reviewFilters[0])?.label ?? reviewFilters[0]
                        : `${reviewFilters.length} selected`}
                  </span>
                  <ChevronsUpDown className="size-3.5 shrink-0 opacity-50" />
                </Button>
              </PopoverTrigger>
              <PopoverContent className="w-56 p-2 space-y-1 shadow-md border-slate-200/80" align="start">
                <div className="flex items-center justify-between px-2 py-1.5 border-b border-slate-100 dark:border-slate-800 mb-1">
                  <span className="text-[11px] font-semibold text-slate-400 dark:text-slate-400 uppercase tracking-wider">Filter Status</span>
                  {reviewFilters.length > 0 && (
                    <button
                      onClick={() => checkUnsavedChanges(() => { setReviewFilters([]); setPage(1); })}
                      className="text-[11px] font-medium text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 cursor-pointer"
                    >
                      Clear
                    </button>
                  )}
                </div>
                {REVIEW_FILTER_OPTIONS.filter((o) => o.value !== "all").map((o) => {
                  const isSelected = reviewFilters.includes(o.value);
                  return (
                    <label
                      key={o.value}
                      className="flex items-center gap-2.5 px-2 py-1.5 rounded-md hover:bg-slate-100/70 dark:hover:bg-slate-800/60 text-xs font-normal text-slate-700 dark:text-slate-200 cursor-pointer select-none"
                    >
                      <input
                        type="checkbox"
                        checked={isSelected}
                        onChange={(e) => {
                          checkUnsavedChanges(() => {
                            const updated = e.target.checked
                              ? [...reviewFilters, o.value]
                              : reviewFilters.filter((v) => v !== o.value);
                            setReviewFilters(updated);
                            setPage(1);
                          });
                        }}
                        className="h-3.5 w-3.5 accent-primary rounded border-slate-300 cursor-pointer shrink-0"
                      />
                      <span>{o.label}</span>
                    </label>
                  );
                })}
              </PopoverContent>
            </Popover>
          )}

          {/* Outcome dropdown pill */}
          {!isDbOnlyFilter && (
            <Popover>
              <PopoverTrigger asChild>
                <Button
                  variant="outline"
                  className="h-10 rounded-md border border-slate-200/80 bg-white px-4 py-1.5 text-sm shadow-[0_2px_8px_-3px_rgba(0,0,0,0.05)] hover:bg-slate-50/80 transition-all flex items-center gap-2 cursor-pointer focus:ring-1 focus:ring-violet-500 focus:border-violet-500 font-normal w-auto [&_svg]:size-3.5"
                >
                  <span className="text-slate-500 font-semibold text-xs">Outcome</span>
                  <span className="bg-gray-100 text-gray-700 px-2 py-0.5 rounded-full text-[11px] font-bold tracking-wide max-w-[150px] truncate">
                    {outcomeFilters.length === 0
                      ? "All Outcomes"
                      : outcomeFilters.length === 1
                        ? (OUTCOME_FILTER_OPTIONS[fileType ?? FILE_TYPES.unit_address] ?? OUTCOME_FILTER_OPTIONS[FILE_TYPES.unit_address]).find((o) => o.value === outcomeFilters[0])?.label ?? outcomeFilters[0]
                        : `${outcomeFilters.length} selected`}
                  </span>
                  <ChevronsUpDown className="size-3.5 shrink-0 opacity-50" />
                </Button>
              </PopoverTrigger>
              <PopoverContent className="w-64 p-2 space-y-1 shadow-md border-slate-200/80" align="start">
                <div className="flex items-center justify-between px-2 py-1.5 border-b border-slate-100 dark:border-slate-800 mb-1">
                  <span className="text-[11px] font-semibold text-slate-400 dark:text-slate-400 uppercase tracking-wider">Filter Outcome</span>
                  {outcomeFilters.length > 0 && (
                    <button
                      onClick={() => checkUnsavedChanges(() => { setOutcomeFilters([]); setPage(1); })}
                      className="text-[11px] font-medium text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 cursor-pointer"
                    >
                      Clear
                    </button>
                  )}
                </div>
                {(OUTCOME_FILTER_OPTIONS[fileType ?? FILE_TYPES.unit_address] ?? OUTCOME_FILTER_OPTIONS[FILE_TYPES.unit_address]).filter((o) => o.value !== "all").map((o) => {
                  const isSelected = outcomeFilters.includes(o.value);
                  return (
                    <label
                      key={o.value}
                      className="flex items-center gap-2.5 px-2 py-1.5 rounded-md hover:bg-slate-100/70 dark:hover:bg-slate-800/60 text-xs font-normal text-slate-700 dark:text-slate-200 cursor-pointer select-none"
                    >
                      <input
                        type="checkbox"
                        checked={isSelected}
                        onChange={(e) => {
                          checkUnsavedChanges(() => {
                            const updated = e.target.checked
                              ? [...outcomeFilters, o.value]
                              : outcomeFilters.filter((v) => v !== o.value);
                            setOutcomeFilters(updated);
                            setPage(1);
                          });
                        }}
                        className="h-3.5 w-3.5 accent-primary rounded border-slate-300 cursor-pointer shrink-0"
                      />
                      <span>{o.label}</span>
                    </label>
                  );
                })}
              </PopoverContent>
            </Popover>
          )}

          {/* Match Type dropdown pill */}
          {!isDbOnlyFilter && (
            <Popover>
              <PopoverTrigger asChild>
                <Button
                  variant="outline"
                  className="h-10 rounded-md border border-slate-200/80 bg-white px-4 py-1.5 text-sm shadow-[0_2px_8px_-3px_rgba(0,0,0,0.05)] hover:bg-slate-50/80 transition-all flex items-center gap-2 cursor-pointer focus:ring-1 focus:ring-violet-500 focus:border-violet-500 font-normal w-auto [&_svg]:size-3.5"
                >
                  <span className="text-slate-500 font-semibold text-xs">Match Type</span>
                  <span className="bg-gray-100 text-gray-700 px-2 py-0.5 rounded-full text-[11px] font-bold tracking-wide">
                    {matchFilters.length === 0
                      ? "All Match Types"
                      : matchFilters.length === 1
                        ? MATCH_FILTER_OPTIONS.find((o) => o.value === matchFilters[0])?.label ?? matchFilters[0]
                        : `${matchFilters.length} selected`}
                  </span>
                  <ChevronsUpDown className="size-3.5 shrink-0 opacity-50" />
                </Button>
              </PopoverTrigger>
              <PopoverContent className="w-56 p-2 space-y-1 shadow-md border-slate-200/80" align="start">
                <div className="flex items-center justify-between px-2 py-1.5 border-b border-slate-100 dark:border-slate-800 mb-1">
                  <span className="text-[11px] font-semibold text-slate-400 dark:text-slate-400 uppercase tracking-wider">Filter Match Type</span>
                  {matchFilters.length > 0 && (
                    <button
                      onClick={() => checkUnsavedChanges(() => { setMatchFilters([]); setPage(1); })}
                      className="text-[11px] font-medium text-slate-500 hover:text-slate-800 dark:hover:text-slate-200 cursor-pointer"
                    >
                      Clear
                    </button>
                  )}
                </div>
                {MATCH_FILTER_OPTIONS.filter((o) => o.value !== "all").map((o) => {
                  const isSelected = matchFilters.includes(o.value);
                  return (
                    <label
                      key={o.value}
                      className="flex items-center gap-2.5 px-2 py-1.5 rounded-md hover:bg-slate-100/70 dark:hover:bg-slate-800/60 text-xs font-normal text-slate-700 dark:text-slate-200 cursor-pointer select-none"
                    >
                      <input
                        type="checkbox"
                        checked={isSelected}
                        onChange={(e) => {
                          checkUnsavedChanges(() => {
                            const updated = e.target.checked
                              ? [...matchFilters, o.value]
                              : matchFilters.filter((v) => v !== o.value);
                            setMatchFilters(updated);
                            setPage(1);
                          });
                        }}
                        className="h-3.5 w-3.5 accent-primary rounded border-slate-300 cursor-pointer shrink-0"
                      />
                      <span>{o.label}</span>
                    </label>
                  );
                })}
              </PopoverContent>
            </Popover>
          )}

          {/* Score filters pill */}
          {!isDbOnlyFilter && (
            <ScoreFilterPopover
              value={scoreFilters}
              onApply={(f) => checkUnsavedChanges(() => { setScoreFilters(f); setPage(1); })}
            />
          )}

          {/* Clear all filters */}
          {hasActiveFilters && (
            <Button
              variant="ghost"
              onClick={handleClearAllFilters}
              className="h-10 px-3 text-xs font-medium text-slate-500 hover:text-slate-900 hover:bg-slate-100 gap-1.5 cursor-pointer [&_svg]:size-3.5"
            >
              <X />
              Clear filters
            </Button>
          )}

          {/* Project picker dropdown pill */}
          {!isDbOnlyFilter && (
            <Popover open={projectComboOpen} onOpenChange={setProjectComboOpen}>
              <PopoverTrigger asChild>
                <Button
                  variant="outline"
                  role="combobox"
                  aria-expanded={projectComboOpen}
                  className="h-10 rounded-md border border-slate-200/80 bg-white px-4 py-1.5 text-sm shadow-[0_2px_8px_-3px_rgba(0,0,0,0.05)] hover:bg-slate-50/80 transition-all flex items-center gap-2 cursor-pointer focus:ring-1 focus:ring-violet-500 focus:border-violet-500 font-normal w-auto [&_svg]:size-3.5 ml-auto"
                >
                  <span className="text-slate-500 font-semibold text-xs">Projects</span>
                  <span className="bg-slate-100 text-slate-700 px-2 py-0.5 rounded-full text-[11px] font-bold tracking-wide max-w-[150px] truncate">
                    {selectedProjectKey === "all"
                      ? `All (${projectsList.length})`
                      : projectsList.find((p) => p.ProjectId === selectedProjectKey)?.FileName ?? "Select Project…"}
                  </span>
                  <ChevronsUpDown className="size-3.5 shrink-0 opacity-50" />
                </Button>
              </PopoverTrigger>
              <PopoverContent className="w-72 p-0" align="end">
                <Command>
                  <CommandInput placeholder="Search project…" />
                  <CommandList>
                    <CommandEmpty>No project found.</CommandEmpty>
                    <CommandGroup>
                      <CommandItem
                        value="all"
                        onSelect={() => {
                          if (hasUnsavedChanges) { toast.error("You have unsaved changes. Please save or discard them before changing filters."); return; }
                          setSelectedProjectKey("all");
                          setPage(1);
                          setProjectComboOpen(false);
                        }}
                      >
                        <Check className={cn("mr-2 size-4", selectedProjectKey === "all" ? "opacity-100" : "opacity-0")} />
                        All Projects ({projectsList.length})
                      </CommandItem>
                      {projectsList.map((p) => {
                        const key = p.Id;
                        const label = p.FileName || p.ProjectId;
                        return (
                          <CommandItem
                            key={key}
                            value={label}
                            onSelect={() => {
                              if (hasUnsavedChanges) { toast.error("You have unsaved changes. Please save or discard them before changing filters."); return; }
                              if (isDbOnlyFilter) {
                                setIsDbOnlyFilter(false);
                              }
                              setSelectedProjectKey(key);
                              setPage(1);
                              setProjectComboOpen(false);
                            }}
                          >
                            <Check className={cn("mr-2 size-4", selectedProjectKey === key ? "opacity-100" : "opacity-0")} />
                            <span>{label} ({p.Count})</span>
                          </CommandItem>
                        );
                      })}
                    </CommandGroup>
                  </CommandList>
                </Command>
              </PopoverContent>
            </Popover>
          )}

        </div>
      </div>







      {/* Download Report modal */}
      {reportError && (
        <div className="flex items-center gap-2 text-sm text-red-600 bg-red-50 border border-red-200 rounded-lg px-3 py-2">
          <AlertCircle className="size-4 shrink-0" /> {reportError}
        </div>
      )}

      {/* Apply confirmation modal */}
      {applyConfirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="bg-white rounded-2xl shadow-2xl w-full max-w-lg overflow-hidden flex flex-col max-h-[90vh]">
            {/* Header */}
            <div className="flex items-start gap-4 px-6 pt-6 pb-4 shrink-0">
              <div className="size-11 rounded-full bg-amber-100 flex items-center justify-center shrink-0 mt-0.5">
                <TriangleAlert className="size-5 text-amber-600" />
              </div>
              <div>
                <h3 className="font-bold text-foreground text-lg leading-tight">Apply records to database?</h3>
                <p className="text-sm text-muted-foreground mt-1">This will write all approved records to the live database. This action cannot be undone.</p>
              </div>
            </div>

            {/* Stats */}
            <div className="px-6 pb-4 space-y-4 flex-1 min-h-0 overflow-y-auto">
              <div className="grid grid-cols-2 gap-3">
                <div className="bg-green-50 border border-green-200 rounded-xl p-4 text-center">
                  <div className="text-3xl font-bold text-green-700">{brandReadyToApply.toLocaleString()}</div>
                  <div className="text-xs font-medium text-green-600 mt-1">Ready to Apply</div>
                  <div className="text-xs text-green-500 mt-0.5">
                    {applyOption === "all" ? "approved records" : "matching selected filters"}
                  </div>
                </div>
                <div className={`border rounded-xl p-4 text-center ${brandWillBeSkipped > 0 ? "bg-amber-50 border-amber-200" : "bg-muted/50 border-border"}`}>
                  <div className={`text-3xl font-bold ${brandWillBeSkipped > 0 ? "text-amber-600" : "text-muted-foreground"}`}>{brandWillBeSkipped.toLocaleString()}</div>
                  <div className={`text-xs font-medium mt-1 ${brandWillBeSkipped > 0 ? "text-amber-600" : "text-muted-foreground"}`}>Will Be Skipped</div>
                  <div className={`text-xs mt-0.5 ${brandWillBeSkipped > 0 ? "text-amber-500" : "text-muted-foreground"}`}>
                    {applyOption === "all" ? "still pending review" : "pending & unselected"}
                  </div>
                </div>
              </div>

              {/* Selection Options */}
              <div className="space-y-2 border-t border-border pt-4">
                <label className="text-sm font-semibold text-foreground">Apply Options</label>
                <div className="flex gap-4">
                  <label className="flex items-center gap-2 text-sm cursor-pointer select-none">
                    <input
                      type="radio"
                      name="applyOption"
                      checked={applyOption === "all"}
                      onChange={() => setApplyOption("all")}
                      className="h-4 w-4 accent-primary"
                    />
                    <span>All approved records</span>
                  </label>
                  <label className="flex items-center gap-2 text-sm cursor-pointer select-none">
                    <input
                      type="radio"
                      name="applyOption"
                      checked={applyOption === "filtered"}
                      onChange={() => setApplyOption("filtered")}
                      className="h-4 w-4 accent-primary"
                    />
                    <span>Apply with filters</span>
                  </label>
                </div>
              </div>

              {applyOption === "filtered" && (
                <div className="space-y-4 bg-muted/30 border border-border rounded-xl p-4 animate-in fade-in duration-200">
                  <div className="space-y-2">
                    <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">Filter by Outcome</span>
                    <p className="text-xs text-muted-foreground">Leave all unchecked to include all outcomes.</p>
                    <div className="grid grid-cols-1 gap-2 mt-1">
                      {(OUTCOME_CHECKBOXES[fileType ?? FILE_TYPES.unit_address] ?? []).map((item) => (
                        <label key={item.value} className="flex items-center gap-2 text-sm cursor-pointer select-none py-0.5">
                          <input
                            type="checkbox"
                            checked={selectedOutcomes.includes(item.value)}
                            onChange={(e) => {
                              if (e.target.checked) {
                                setSelectedOutcomes([...selectedOutcomes, item.value]);
                              } else {
                                setSelectedOutcomes(selectedOutcomes.filter((x) => x !== item.value));
                              }
                            }}
                            className="h-4 w-4 accent-primary rounded"
                          />
                          <span>{item.label}</span>
                        </label>
                      ))}
                    </div>
                  </div>
                  <div className="space-y-2 border-t border-border pt-3">
                    <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">Filter by Match Type</span>
                    <p className="text-xs text-muted-foreground">Leave all unchecked to include all match types.</p>
                    <div className="grid grid-cols-2 gap-2 mt-1">
                      {MATCH_TYPE_APPLY_OPTIONS.map((item) => (
                        <label key={item.value} className="flex items-center gap-2 text-sm cursor-pointer select-none py-0.5">
                          <input
                            type="checkbox"
                            checked={selectedMatchTypes.includes(item.value)}
                            onChange={(e) => {
                              if (e.target.checked) {
                                setSelectedMatchTypes([...selectedMatchTypes, item.value]);
                              } else {
                                setSelectedMatchTypes(selectedMatchTypes.filter((x) => x !== item.value));
                              }
                            }}
                            className="h-4 w-4 accent-primary rounded"
                          />
                          <span>{item.label}</span>
                        </label>
                      ))}
                    </div>
                  </div>
                  <div className="space-y-2 border-t border-border pt-3">
                    <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">Filter by Score</span>
                    <p className="text-xs text-muted-foreground">Leave a score blank to ignore it. All filled scores must match.</p>
                    <div className="mt-1">
                      <ScoreFilterFields value={selectedScoreFilters} onChange={setSelectedScoreFilters} />
                    </div>
                  </div>
                </div>
              )}

              {brandWillBeSkipped > 0 && (
                <div className="flex items-start gap-2.5 text-sm text-amber-700 bg-amber-50 border border-amber-200 rounded-xl px-4 py-3">
                  <TriangleAlert className="size-4 shrink-0 mt-0.5" />
                  <span>
                    <strong>{brandWillBeSkipped}</strong> record{brandWillBeSkipped !== 1 ? "s" : ""} will be skipped during this apply (
                    {brand && brand.NeedReview > 0 ? `${brand.NeedReview} pending review` : ""}
                    {brand && brand.NeedReview > 0 && brandUnselectedApproved > 0 ? " + " : ""}
                    {brandUnselectedApproved > 0 ? `${brandUnselectedApproved} unselected approved` : ""}
                    ).
                  </span>
                </div>
              )}
            </div>

            {/* Actions */}
            <div className="flex gap-3 px-6 py-4 border-t border-border justify-end shrink-0">
              <Button variant="outline" className="h-10 px-5 text-sm" onClick={() => { setApplyConfirmOpen(false); setSelectedOutcomes([]); setSelectedMatchTypes([]); setSelectedScoreFilters([]); setApplyOption("filtered"); }}>
                Cancel
              </Button>
              <Button className="h-10 px-6 text-sm bg-primary hover:bg-primary/90 text-white" onClick={() => setApplyFinalConfirmOpen(true)}>
                Yes, Apply to DB
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Final apply confirmation modal */}
      {applyFinalConfirmOpen && (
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
            <div className="flex gap-3 px-6 py-4 border-t border-border justify-end">
              <Button variant="outline" className="h-10 px-5 text-sm" onClick={() => setApplyFinalConfirmOpen(false)}>
                Cancel
              </Button>
              <Button
                className="h-10 px-6 text-sm bg-primary hover:bg-primary/90 text-white"
                onClick={() => { setApplyFinalConfirmOpen(false); handleApplyConfirmed(); }}
              >
                Yes, Apply to DB
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* AG Grid */}
      <BrandRecordsGrid
        ref={gridRef}
        records={records}
        loading={loading}
        total={total}
        page={page}
        totalPages={totalPages}
        onPageChange={(p) => {
          if (hasUnsavedChanges) {
            toast.error("You have unsaved changes. Please save or discard them before changing pages.");
            return;
          }
          setPage(p);
        }}
        onUnsavedChangesChange={setHasUnsavedChanges}
        fileType={fileType}
        subType={fileType === FILE_TYPES.partial_update && subTypeFilter !== "all" ? subTypeFilter : undefined}
        sortField={sortField}
        sortDir={sortDir}
        onSortRequested={handleSortRequested}
        brandName={decoded}
        onRecordsUpdated={(updatedList, deletedIds) => {
          if (deletedIds && deletedIds.length > 0) {
            setRecords((prev) => prev.filter((r) => !deletedIds.includes(r.Id)));
            setTotal((prev) => Math.max(0, prev - deletedIds.length));
          } else if (updatedList && updatedList.length > 0) {
            setRecords((prev) =>
              prev.map((rec) => {
                const matched = updatedList.find((u) => u.Id === rec.Id);
                return matched ? matched : rec;
              })
            );
          } else {
            // Reload records after save (stay on current page)
            fetchRecords(page);
          }
          // Also refresh brand summary counts
          brandService.getBrand(decoded, fileType).then(setBrand).catch(() => { });
        }}
        excludeApproved={excludeApproved}
        onExcludeApprovedChange={setExcludeApproved}
        excludeApplied={excludeApplied}
        onExcludeAppliedChange={setExcludeApplied}
        dbOnly={isDbOnlyFilter}
        hideDbOnly={!(projectsList.length > 0)}
        onDbOnlyChange={(checked) => {
          if (checked && selectedProjectKey !== "all") {
            setSelectedProjectKey("all");
          }
          setIsDbOnlyFilter(checked);
          if (checked) {
            setOutcomeFilters([]);
            setMatchFilters([]);
            setReviewFilters([]);
          }
        }}
        hasPendingRecords={(brand?.PendingCount ?? 0) > 0 || records.some((r) => r.ReviewStatus === "pending")}
      />
      {/* Complete Confirmation Dialog */}
      {completeConfirmOpen && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white dark:bg-slate-900 rounded-xl shadow-xl border border-border max-w-md w-full p-6 space-y-4">
            <div className="flex items-center gap-3 text-emerald-600">
              <div className="size-10 rounded-full bg-emerald-100 flex items-center justify-center shrink-0">
                <Check className="size-5" />
              </div>
              <div>
                <h3 className="font-semibold text-lg text-foreground">Mark Brand as Archived?</h3>
                <p className="text-xs text-muted-foreground">{decoded}</p>
              </div>
            </div>
            <p className="text-sm text-muted-foreground leading-relaxed">
              This will update all currently <strong>Applied</strong> records for this brand to <strong>Archived</strong> status.
              <br /><br />
              Archived records will be removed from the Brand view, but remain visible at the Project level. Other pending or approved records will remain as they are.
            </p>
            <div className="flex items-center justify-end gap-2 pt-2">
              <Button variant="outline" size="sm" onClick={() => setCompleteConfirmOpen(false)} disabled={completingBrand}>
                Cancel
              </Button>
              <Button size="sm" onClick={handleMarkComplete} disabled={completingBrand} className="bg-emerald-600 hover:bg-emerald-700 text-white gap-1.5">
                {completingBrand ? <span className="size-3.5 border-2 border-white/30 border-t-white rounded-full animate-spin" /> : <Check className="size-3.5" />}
                Confirm Archive
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
