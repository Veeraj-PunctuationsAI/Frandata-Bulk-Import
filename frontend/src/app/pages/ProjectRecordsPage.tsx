import React, { useEffect, useRef, useState } from "react";
import { useParams, useNavigate } from "react-router";
import { Button } from "../components/ui/button";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "../components/ui/select";
import { ArrowLeft, FileText, Search, Upload, TriangleAlert, RefreshCw, Loader2, Check, ChevronsUpDown, AlertCircle, Info, XCircle, SlidersHorizontal, Download, X } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "../components/ui/popover";
import { Command, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "../components/ui/command";
import { cn } from "../components/ui/utils";
import { importService } from "../services/importService";
import { useImportJobStore } from "../store/uiStore";
import { ProjectResponse, RecordResponse, MatchType, Outcome } from "../types";
import BrandRecordsGrid, { BrandRecordsGridRef } from "../components/projects/BrandRecordsGrid";
import { ScoreFilterPopover, ScoreFilterFields, encodeScoreFilters, type ScoreFilter } from "../components/projects/ScoreFilters";
import { toast } from "sonner";
import { SUB_TYPE_LABEL, STATUS_STYLE, REVIEW_FILTER_OPTIONS, MATCH_FILTER_OPTIONS, OUTCOME_FILTER_OPTIONS, SEARCH_FIELDS_BY_FILE_TYPE, SEARCH_FIELDS_BY_SUB_TYPE, MATCH_TYPE_APPLY_OPTIONS, OUTCOMES, FILE_TYPES, FILE_TYPE_LABEL } from "../constants/records";

const PAGE_SIZE = 100;

export default function ProjectRecordsPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const navigate = useNavigate();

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

  const [project, setProject] = useState<ProjectResponse | null>(null);
  const [loadingProject, setLoadingProject] = useState(true);
  const [records, setRecords] = useState<RecordResponse[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);

  const [reviewFilters, setReviewFilters] = useState<string[]>([]);
  const [matchFilters, setMatchFilters] = useState<string[]>([]);
  const [outcomeFilters, setOutcomeFilters] = useState<string[]>([]);
  const [scoreFilters, setScoreFilters] = useState<ScoreFilter[]>([]);

  const [statusPopoverOpen, setStatusPopoverOpen] = useState(false);
  const [outcomePopoverOpen, setOutcomePopoverOpen] = useState(false);
  const [matchPopoverOpen, setMatchPopoverOpen] = useState(false);
  const [excludeApproved, setExcludeApproved] = useState(false);
  const [excludeApplied, setExcludeApplied] = useState(false);
  const [sortField, setSortField] = useState<string | null>(null);
  const [sortDir, setSortDir] = useState<"asc" | "desc" | null>(null);
  const [search, setSearch] = useState("");
  const [searchField, setSearchField] = useState("brand_name");
  const [page, setPage] = useState(1);
  const [refreshing, setRefreshing] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [hasUnsavedChanges, setHasUnsavedChanges] = useState(false);
  const [applyOption, setApplyOption] = useState<"all" | "filtered">("all");
  const [selectedOutcomes, setSelectedOutcomes] = useState<string[]>([]);
  const [selectedMatchTypes, setSelectedMatchTypes] = useState<string[]>([]);
  const [selectedScoreFilters, setSelectedScoreFilters] = useState<ScoreFilter[]>([]);
  const [scoreMatchCount, setScoreMatchCount] = useState<number | null>(null);
  const [selectedBrands, setSelectedBrands] = useState<string[]>([]);
  const [outcomeStats, setOutcomeStats] = useState<{ Outcome: string; MatchType: string; ReviewStatus: string; Count: number }[]>([]);
  const [brandsList, setBrandsList] = useState<{ BrandName: string | null; Fruns: number | null; Count: number }[]>([]);
  const [selectedBrandKey, setSelectedBrandKey] = useState("all");
  const [brandComboOpen, setBrandComboOpen] = useState(false);

  const [applyConfirmOpen, setApplyConfirmOpen] = useState(false);
  const [applyFinalConfirmOpen, setApplyFinalConfirmOpen] = useState(false);
  const [refreshConfirmOpen, setRefreshConfirmOpen] = useState(false);
  const [infoPopoverOpen, setInfoPopoverOpen] = useState(false);
  const { setImportJob } = useImportJobStore();
  const lastJobCompletedAt = useImportJobStore((s) => s.lastJobCompletedAt);

  const searchTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const [activeProjectId, setActiveProjectId] = useState<string | null>(null);

  // Keep subType in a ref so changes don't re-trigger the records effect
  const subTypeRef = useRef<string | null | undefined>(undefined);

  const totalPages = Math.ceil(total / PAGE_SIZE) || 1;

  // Load project summary once
  useEffect(() => {
    if (!projectId) return;
    setLoadingProject(true);
    setProject(null);
    subTypeRef.current = undefined;
    importService.getProject(projectId)
      .then((p) => { subTypeRef.current = p?.SubType ?? null; setProject(p); })
      .catch(() => setProject(null))
      .finally(() => setLoadingProject(false));
  }, [projectId]);

  // Reset all filters/state when navigating to a different project
  useEffect(() => {
    setActiveProjectId(null);
    setPage(1);
    setReviewFilters([]);
    setMatchFilters([]);
    setOutcomeFilters([]);
    setExcludeApproved(false);
    setSortField(null);
    setSortDir(null);
    setSearch("");
    setSelectedBrandKey("all");
    setRecords([]);
    setTotal(0);
    setActiveProjectId(projectId ?? null);
  }, [projectId]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!projectId) return;
    importService.getProjectBrands(projectId)
      .then(setBrandsList)
      .catch(() => setBrandsList([]));
  }, [projectId, lastJobCompletedAt]);

  const fetchRecords = (p: number, subType?: string | null, overrides: Record<string, any> = {}) => {
    if (!activeProjectId || activeProjectId !== projectId) return;
    const params: Record<string, any> = {
      skip: (p - 1) * PAGE_SIZE,
      limit: PAGE_SIZE,
    };
    if (excludeApproved) params.exclude_approved = true;
    if (excludeApplied) params.exclude_applied = true;
    if (sortField) params.sort_by = sortField;
    if (sortDir) params.sort_dir = sortDir;
    if (reviewFilters.length > 0) params.review_status = reviewFilters.join(",");
    if (matchFilters.length > 0) params.match_type = matchFilters.join(",");
    if (scoreFilters.length > 0) params.score_filters = encodeScoreFilters(scoreFilters).join(",");
    if (outcomeFilters.length > 0) {
      params.outcome = outcomeFilters.join(",");
      if (outcomeFilters.includes(OUTCOMES.existing_unit_transfer_franchisee)) {
        params.with_matched_franchisee_id = true;
      }
    }
    if (subType) params.sub_type = subType;
    const trimmedSearch = search.trim();
    if (trimmedSearch && trimmedSearch.length >= 3) params.search = trimmedSearch;
    if (trimmedSearch && trimmedSearch.length >= 3) params.search_field = searchField;

    if (selectedBrandKey !== "all") {
      const parts = selectedBrandKey.split("|");
      if (parts[0]) params.brand_name = parts[0];
      if (parts[1] && parts[1] !== "null") params.fruns = parseInt(parts[1], 10);
    }

    Object.assign(params, overrides);

    requestCountRef.current += 1;
    const currentRequestId = requestCountRef.current;

    setLoading(true);
    importService.getRecords(projectId, params)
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
          setOutcomeFilters([]);
        }
        setRecords([]);
      })
      .finally(() => {
        if (currentRequestId !== requestCountRef.current) return;
        setLoading(false);
      });
  };

  useEffect(() => {
    if (!activeProjectId || activeProjectId !== projectId) return;
    fetchRecords(page, subTypeRef.current);
  }, [activeProjectId, page, reviewFilters, matchFilters, outcomeFilters, scoreFilters, excludeApproved, excludeApplied, sortField, sortDir, selectedBrandKey]); // eslint-disable-line react-hooks/exhaustive-deps

  // Re-fetch when any background job completes
  useEffect(() => {
    if (!lastJobCompletedAt || !projectId || !activeProjectId) return;
    importService.getProject(projectId).then((p) => { subTypeRef.current = p?.SubType ?? null; setProject(p); }).catch(() => { });
    fetchRecords(page, subTypeRef.current);
  }, [lastJobCompletedAt, activeProjectId]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (applyConfirmOpen && projectId) {
      importService.getProjectOutcomeStats(projectId)
        .then(setOutcomeStats)
        .catch(() => setOutcomeStats([]));
    }
  }, [applyConfirmOpen, projectId]);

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
        fetchRecords(1, project?.SubType, { search: trimmed || undefined, skip: 0 });
      }, 350);
    }
  };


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

  const handleFilterChange = (setter: (v: any) => void) => (val: any) => {
    if (hasUnsavedChanges) {
      toast.error("You have unsaved changes. Please save or discard them before changing filters.");
      return;
    }
    setPage(1);
    setter(val);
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
    excludeApproved || excludeApplied || search.trim() !== "" || selectedBrandKey !== "all";

  const handleClearAllFilters = () => checkUnsavedChanges(() => {
    if (searchTimer.current) clearTimeout(searchTimer.current);
    setReviewFilters([]);
    setMatchFilters([]);
    setOutcomeFilters([]);
    setScoreFilters([]);
    setExcludeApproved(false);
    setExcludeApplied(false);
    setSearch("");
    setSelectedBrandKey("all");
    setPage(1);
  });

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

  const handleOpenApplyModal = () => {
    if (hasUnsavedChanges) {
      toast.error("You have unsaved changes. Please save or discard them first.");
      return;
    }

    const initialBrands = selectedBrandKey !== "all" ? [selectedBrandKey] : [];

    setApplyOption("filtered");
    setSelectedOutcomes([...outcomeFilters]);
    setSelectedMatchTypes([...matchFilters]);
    setSelectedScoreFilters([...scoreFilters]);
    setSelectedBrands(initialBrands);

    setApplyConfirmOpen(true);
  };

  const handleApplyConfirmed = async () => {
    if (applyOption === "filtered" && selectedOutcomes.length === 0 && selectedMatchTypes.length === 0 && selectedBrands.length === 0 && selectedScoreFilters.length === 0) {
      toast.error("Please select at least one outcome, match type, brand or score filter to apply.");
      return;
    }
    setApplyConfirmOpen(false);
    try {
      const payload = applyOption === "filtered"
        ? {
          ...(selectedOutcomes.length > 0 ? { Outcomes: selectedOutcomes } : {}),
          ...(selectedMatchTypes.length > 0 ? { MatchTypes: selectedMatchTypes } : {}),
          ...(selectedBrands.length > 0 ? { Brands: selectedBrands } : {}),
          ...(selectedScoreFilters.length > 0 ? { ScoreFilters: encodeScoreFilters(selectedScoreFilters) } : {}),
        }
        : undefined;
      const res = await importService.applyProject(projectId!, payload);
      setImportJob({
        taskId: res.TaskId,
        projectId: projectId!,
        fileName: project?.FileName ?? projectId!,
        taskType: "apply_project",
        status: "processing",
        progress: null,
      });
      toast.success("Apply job queued");
    } catch {
      toast.error("Failed to queue apply job");
    }
  };

  const handleRefreshMatching = async () => {
    if (!projectId) return;
    setRefreshing(true);
    try {
      const res = await importService.refreshMatching(projectId);
      setImportJob({
        taskId: res.TaskId,
        projectId: projectId,
        fileName: project?.FileName ?? projectId,
        taskType: "import",
        status: "processing",
        progress: null,
      });
      toast.success("Matching refresh job started.");
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      toast.error(typeof detail === "string" ? detail : "Failed to refresh matching.");
    } finally {
      setRefreshing(false);
    }
  };

  const handleExport = async () => {
    if (!projectId) return;
    setExporting(true);
    try {
      await importService.exportProject(projectId);
    } catch {
      toast.error("Export failed. Please try again.");
    } finally {
      setExporting(false);
    }
  };

  const handleCancel = async () => {
    if (!projectId) return;
    setCancelling(true);
    try {
      await importService.cancelProjectImport(projectId);
      toast.success("Import process has been cancelled.");
      const updatedProj = await importService.getProject(projectId);
      setProject(updatedProj);
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      toast.error(typeof detail === "string" ? detail : "Failed to cancel project import.");
    } finally {
      setCancelling(false);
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

  const pending = project
    ? Math.max(0, project.TotalRows - project.ApprovedCount - project.RejectedCount - (project.AppliedCount ?? 0))
    : 0;

  useEffect(() => {
    if (!applyConfirmOpen || applyOption !== "filtered" || selectedScoreFilters.length === 0 || !projectId) {
      setScoreMatchCount(null);
      return;
    }
    let cancelled = false;
    const base: Record<string, any> = {
      review_status: "approved",
      ...(selectedOutcomes.length > 0 ? { outcome: selectedOutcomes.join(",") } : {}),
      ...(selectedMatchTypes.length > 0 ? { match_type: selectedMatchTypes.join(",") } : {}),
      score_filters: encodeScoreFilters(selectedScoreFilters).join(","),
      skip: 0, limit: 1,
    };
    // Brands are OR-ed on apply; the list endpoint takes one brand, so sum per brand.
    const brandParams = selectedBrands.length > 0
      ? selectedBrands.map((key) => {
          const [name, fruns] = key.split("|");
          return { ...(name ? { brand_name: name } : {}), ...(fruns && fruns !== "null" ? { fruns: Number(fruns) } : {}) };
        })
      : [{}];
    Promise.all(brandParams.map((bp) => importService.getRecords(projectId, { ...base, ...bp })))
      .then((rs) => { if (!cancelled) setScoreMatchCount(rs.reduce((n, r) => n + r.Total, 0)); })
      .catch(() => { if (!cancelled) setScoreMatchCount(0); });
    return () => { cancelled = true; };
  }, [applyConfirmOpen, applyOption, projectId, selectedOutcomes, selectedMatchTypes, selectedBrands, selectedScoreFilters]);

  const totalApproved = project?.ApprovedCount ?? 0;

  const noFiltersSelected = selectedOutcomes.length === 0 && selectedMatchTypes.length === 0 && selectedBrands.length === 0 && selectedScoreFilters.length === 0;

  const projectReadyToApply = applyOption === "all"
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

  const projectUnselectedApproved = applyOption === "all" ? 0 : totalApproved - projectReadyToApply;

  const projectWillBeSkipped = pending + projectUnselectedApproved;

  const statusLabel = project
    ? project.Status.charAt(0).toUpperCase() + project.Status.slice(1)
    : "";
  const statusStyle = project ? (STATUS_STYLE[project.Status] ?? "bg-slate-100 text-slate-500") : "";

  const fileType = project?.FileType ?? FILE_TYPES.partial_update;
  const subType = project?.SubType ?? null;
  const rawOutcomeOptions = OUTCOME_FILTER_OPTIONS[fileType] ?? OUTCOME_FILTER_OPTIONS[FILE_TYPES.partial_update];
  const outcomeOptions = rawOutcomeOptions.filter(o => o.value !== OUTCOMES.db_only);

  // Compute search field options based on fileType and subType
  const searchFields =
    fileType === FILE_TYPES.partial_update && subType
      ? (SEARCH_FIELDS_BY_SUB_TYPE[subType] ?? SEARCH_FIELDS_BY_FILE_TYPE[FILE_TYPES.partial_update])
      : (SEARCH_FIELDS_BY_FILE_TYPE[fileType] ?? SEARCH_FIELDS_BY_FILE_TYPE[FILE_TYPES.unit_address]);

  // Reset searchField when options change (e.g. project loads)
  useEffect(() => {
    if (!searchFields.find(f => f.value === searchField)) {
      setSearchField(searchFields[0]?.value ?? "company_name");
    }
  }, [fileType, subType]); // eslint-disable-line react-hooks/exhaustive-deps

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
    const overrides: Record<string, any> = { skip: 0 };
    if (trimmed && trimmed.length >= 3) { overrides.search = trimmed; overrides.search_field = searchField; }
    else { overrides.search = undefined; delete overrides.search_field; }
    fetchRecords(1, subType, overrides);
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
        <Button
          variant="ghost"
          onClick={() => {
            if (hasUnsavedChanges) {
              toast.error("You have unsaved changes. Please save or discard them before leaving.");
              return;
            }
            navigate(-1);
          }}
          className="gap-2 mb-3 -ml-2"
        >
          <ArrowLeft className="size-4" /> Back to Projects
        </Button>
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="size-10 rounded-lg bg-violet-50 flex items-center justify-center">
              <FileText className="size-5 text-violet-600" />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h1 className="text-2xl font-bold text-foreground">
                  {project?.FileName ?? projectId}
                </h1>
                {project?.SubType && (
                  <span className="inline-flex items-center px-2 py-0.5 rounded-md bg-violet-100 text-violet-700 text-xs font-medium tracking-wide">
                    {SUB_TYPE_LABEL[project.SubType] ?? project.SubType}
                  </span>
                )}
                {project && (
                  <span className={`inline-flex items-center px-2 py-0.5 rounded-md text-xs font-medium ${statusStyle}`}>
                    {statusLabel}
                  </span>
                )}
                {/* Info / Error button */}
                {project && (
                  <div className="relative">
                    <button
                      type="button"
                      onClick={() => setInfoPopoverOpen((v) => !v)}
                      className={`inline-flex items-center justify-center size-6 rounded-full transition-colors ${project.Status === "failed"
                          ? "bg-red-100 text-red-600 hover:bg-red-200 animate-pulse"
                          : "bg-muted text-muted-foreground hover:bg-muted/80"
                        }`}
                      title={project.Status === "failed" ? "Project failed — click to see error" : "Project info"}
                    >
                      {project.Status === "failed"
                        ? <XCircle className="size-3.5" />
                        : <Info className="size-3.5" />}
                    </button>
                    {infoPopoverOpen && (
                      <>
                        {/* Backdrop */}
                        <div className="fixed inset-0 z-40" onClick={() => setInfoPopoverOpen(false)} />
                        {/* Popover */}
                        <div className="absolute left-0 top-8 z-50 w-80 rounded-xl border border-border bg-white shadow-xl p-4 space-y-3 animate-in fade-in slide-in-from-top-2 duration-150">
                          <div className="flex items-center justify-between">
                            <span className="text-sm font-semibold text-foreground">Project Info</span>
                            <button onClick={() => setInfoPopoverOpen(false)} className="text-muted-foreground hover:text-foreground transition-colors">
                              <XCircle className="size-4" />
                            </button>
                          </div>
                          <div className="space-y-2 text-xs">
                            <div className="flex justify-between">
                              <span className="text-muted-foreground">File</span>
                              <span className="font-medium text-foreground truncate max-w-44 text-right">{project.FileName}</span>
                            </div>
                            <div className="flex justify-between">
                              <span className="text-muted-foreground">File Type</span>
                              <span className="font-medium text-foreground">{FILE_TYPE_LABEL[project.FileType] ?? project.FileType}</span>
                            </div>
                            {project.SubType && (
                              <div className="flex justify-between">
                                <span className="text-muted-foreground">Sub Type</span>
                                <span className="font-medium text-foreground">{SUB_TYPE_LABEL[project.SubType] ?? project.SubType}</span>
                              </div>
                            )}
                            <div className="flex justify-between">
                              <span className="text-muted-foreground">Status</span>
                              <span className={`font-semibold capitalize px-1.5 py-0.5 rounded ${statusStyle}`}>{statusLabel}</span>
                            </div>
                            <div className="flex justify-between">
                              <span className="text-muted-foreground">Created</span>
                              <span className="font-medium text-foreground">
                                {new Date(project.CreatedAt).toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}
                              </span>
                            </div>
                            {project.CompletedAt && (
                              <div className="flex justify-between">
                                <span className="text-muted-foreground">Completed</span>
                                <span className="font-medium text-foreground">
                                  {new Date(project.CompletedAt).toLocaleString(undefined, { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" })}
                                </span>
                              </div>
                            )}
                            <div className="flex justify-between">
                              <span className="text-muted-foreground">Total Rows</span>
                              <span className="font-medium text-foreground">{project.TotalRows.toLocaleString()}</span>
                            </div>
                          </div>
                          {project.Status === "failed" && project.ErrorMessage && (
                            <div className="mt-1 rounded-lg bg-red-50 border border-red-200 p-3 space-y-1">
                              <div className="flex items-center gap-1.5 text-red-700 font-semibold text-xs">
                                <XCircle className="size-3.5 shrink-0" /> Error Details
                              </div>
                              <p className="text-xs text-red-600 break-words whitespace-pre-wrap leading-relaxed">
                                {project.ErrorMessage}
                              </p>
                            </div>
                          )}
                          {project.Status === "failed" && !project.ErrorMessage && (
                            <div className="mt-1 rounded-lg bg-red-50 border border-red-200 p-3">
                              <p className="text-xs text-red-600">The project failed but no error details were recorded.</p>
                            </div>
                          )}
                        </div>
                      </>
                    )}
                  </div>
                )}
              </div>
              {!loadingProject && project && (
                <div>

                  <p className="text-sm text-muted-foreground">
                    {project.TotalRows.toLocaleString()} rows ·{" "}
                    {new Date(project.CreatedAt).toLocaleDateString(undefined, {
                      year: "numeric", month: "short", day: "numeric",
                    })}
                  </p>
                  <p className="text-sm text-muted-foreground">
                    {(project.totalRecords ?? 0).toLocaleString()} Total imported rows
                  </p>
                </div>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2">
            {project?.Status === "processing" && (
              <Button
                variant="destructive"
                size="sm"
                disabled={cancelling}
                onClick={handleCancel}
                className="gap-1.5 h-9 text-xs"
              >
                {cancelling ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <XCircle className="size-3.5" />
                )}
                Stop Process
              </Button>
            )}
            <Button
              variant="outline"
              size="sm"
              disabled={exporting || !project}
              onClick={handleExport}
              className="gap-1.5 h-9 text-xs font-medium border-slate-200 hover:bg-slate-50 text-slate-700 dark:text-slate-200 cursor-pointer"
            >
              {exporting ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Download className="size-3.5 text-slate-500" />
              )}
              Export
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={refreshing || !project || project.Status === "processing" || project.Status === "applying"}
              onClick={() => setRefreshConfirmOpen(true)}
              className="gap-1.5 h-9 text-xs font-medium border-slate-200 hover:bg-slate-50 text-slate-700 dark:text-slate-200 cursor-pointer"
            >
              {refreshing ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <RefreshCw className="size-3.5 text-slate-500" />
              )}
              Refresh Matching
            </Button>
            <Button
              size="sm"
              disabled={records.length === 0 || project?.Status === "processing" || project?.Status === "applying"}
              onClick={handleOpenApplyModal}
              className="gap-1.5 bg-primary hover:bg-primary/90 text-primary-foreground h-9 px-4 text-xs font-semibold rounded-md shadow-sm cursor-pointer ml-1"
            >
              <Upload className="size-3.5" />
              Apply to DB
            </Button>
          </div>
        </div>
      </div>


      {/* Summary stat chips */}
      {!loadingProject && project && (() => {
        const activeMatch = matchFilters;
        const activeReview = reviewFilters;
        const chips: {
          label: string;
          value: number;
          cls: string;
          messageHint: string;
          activeCls: string;
          isActive: boolean;
          onClick: () => void;
        }[] = [
            {
              label: "All",
              value: project.TotalRows,
              cls: "bg-muted text-foreground hover:bg-muted/80",
              messageHint: "Total imported records",
              activeCls: "ring-2 ring-offset-1 ring-foreground/30",
              isActive: activeMatch.length === 0 && activeReview.length === 0 && outcomeFilters.length === 0,
              onClick: () => checkUnsavedChanges(() => { setPage(1); setMatchFilters([]); setReviewFilters([]); setOutcomeFilters([]); }),
            },
            {
              label: "Pending",
              value: project.PendingCount ?? 0,
              cls: "bg-slate-100 text-slate-700 hover:bg-slate-200",
              messageHint: "Pending review and action",
              activeCls: "ring-2 ring-offset-1 ring-slate-400",
              isActive: activeReview.length === 1 && activeReview[0] === "pending",
              onClick: () => checkUnsavedChanges(() => { setPage(1); setReviewFilters(["pending"]); setMatchFilters([]); }),
            },
            {
              label: "Approved",
              value: project.ApprovedCount,
              cls: "bg-green-100 text-green-700 hover:bg-green-200",
              messageHint: "Approved automatically by system or manually by user",
              activeCls: "ring-2 ring-offset-1 ring-green-400",
              isActive: activeReview.length === 1 && activeReview[0] === "approved",
              onClick: () => checkUnsavedChanges(() => { setPage(1); setReviewFilters(["approved"]); setMatchFilters([]); }),
            },
            {
              label: "Rejected",
              value: project.RejectedCount,
              cls: "bg-red-100 text-red-600 hover:bg-red-200",
              messageHint: "Rejected manually or skipped due to system updates",
              activeCls: "ring-2 ring-offset-1 ring-red-400",
              isActive: activeReview.length === 1 && activeReview[0] === "rejected",
              onClick: () => checkUnsavedChanges(() => { setPage(1); setReviewFilters(["rejected"]); setMatchFilters([]); }),
            },
            {
              label: "Applied",
              value: project.AppliedCount ?? 0,
              cls: "bg-blue-100 text-blue-700 hover:bg-blue-200",
              messageHint: "Successfully applied into live database",
              activeCls: "ring-2 ring-offset-1 ring-blue-400",
              isActive: activeReview.length === 1 && activeReview[0] === "applied",
              onClick: () => checkUnsavedChanges(() => { setPage(1); setReviewFilters(["applied"]); setMatchFilters([]); }),
            },
            {
              label: "Archived",
              value: project.ArchivedCount ?? 0,
              cls: "bg-purple-100 text-purple-700 hover:bg-purple-200",
              messageHint: "Archived records",
              activeCls: "ring-2 ring-offset-1 ring-purple-400",
              isActive: activeReview.length === 1 && activeReview[0] === "archived",
              onClick: () => checkUnsavedChanges(() => { setPage(1); setReviewFilters(["archived"]); setMatchFilters([]); }),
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

        {/* Row 1 — Discovery: Search + Brand */}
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

          {/* Statuses multi-select dropdown */}
          <Popover open={statusPopoverOpen} onOpenChange={setStatusPopoverOpen}>
            <PopoverTrigger asChild>
              <Button
                variant="outline"
                className="h-10 rounded-md border border-slate-200/80 bg-white px-4 py-1.5 text-sm shadow-[0_2px_8px_-3px_rgba(0,0,0,0.05)] hover:bg-slate-50/80 transition-all flex items-center gap-2 cursor-pointer focus:ring-1 focus:ring-violet-500 focus:border-violet-500 font-normal w-auto [&_svg]:size-3.5"
              >
                <span className="text-slate-500 font-medium text-xs">Statuses</span>
                <span className="bg-slate-100 text-slate-700 px-2 py-0.5 rounded-full text-[11px] font-semibold tracking-wide">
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
                      className="h-3.5 w-3.5 accent-primary rounded border-slate-300 cursor-pointer"
                    />
                    <span>{o.label}</span>
                  </label>
                );
              })}
            </PopoverContent>
          </Popover>

          {/* Outcomes multi-select dropdown */}
          <Popover open={outcomePopoverOpen} onOpenChange={setOutcomePopoverOpen}>
            <PopoverTrigger asChild>
              <Button
                variant="outline"
                className="h-10 rounded-md border border-slate-200/80 bg-white px-4 py-1.5 text-sm shadow-[0_2px_8px_-3px_rgba(0,0,0,0.05)] hover:bg-slate-50/80 transition-all flex items-center gap-2 cursor-pointer focus:ring-1 focus:ring-violet-500 focus:border-violet-500 font-normal w-auto [&_svg]:size-3.5"
              >
                <span className="text-slate-500 font-medium text-xs">Outcome</span>
                <span className="bg-slate-100 text-slate-700 px-2 py-0.5 rounded-full text-[11px] font-semibold tracking-wide max-w-[150px] truncate">
                  {outcomeFilters.length === 0
                    ? "All Outcomes"
                    : outcomeFilters.length === 1
                      ? outcomeOptions.find((o) => o.value === outcomeFilters[0])?.label ?? outcomeFilters[0]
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
              <div className="max-h-60 overflow-y-auto space-y-0.5 custom-scrollbar pr-1">
                {outcomeOptions.filter((o) => o.value !== "all").map((o) => {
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
                      <span className="leading-tight">{o.label}</span>
                    </label>
                  );
                })}
              </div>
            </PopoverContent>
          </Popover>

          {/* Match Types multi-select dropdown */}
          <Popover open={matchPopoverOpen} onOpenChange={setMatchPopoverOpen}>
            <PopoverTrigger asChild>
              <Button
                variant="outline"
                className="h-10 rounded-md border border-slate-200/80 bg-white px-4 py-1.5 text-sm shadow-[0_2px_8px_-3px_rgba(0,0,0,0.05)] hover:bg-slate-50/80 transition-all flex items-center gap-2 cursor-pointer focus:ring-1 focus:ring-violet-500 focus:border-violet-500 font-normal w-auto [&_svg]:size-3.5"
              >
                <span className="text-slate-500 font-medium text-xs">Match Type</span>
                <span className="bg-slate-100 text-slate-700 px-2 py-0.5 rounded-full text-[11px] font-semibold tracking-wide">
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

          {/* Score filters pill */}
          <ScoreFilterPopover
            value={scoreFilters}
            onApply={(f) => checkUnsavedChanges(() => { setScoreFilters(f); setPage(1); })}
          />

          {/* Brand picker dropdown pill (positioned next to Match Type) */}
          <Popover open={brandComboOpen} onOpenChange={setBrandComboOpen}>
            <PopoverTrigger asChild>
              <Button
                variant="outline"
                role="combobox"
                aria-expanded={brandComboOpen}
                className="h-10 rounded-md border border-slate-200/80 bg-white px-4 py-1.5 text-sm shadow-[0_2px_8px_-3px_rgba(0,0,0,0.05)] hover:bg-slate-50/80 transition-all flex items-center gap-2 cursor-pointer focus:ring-1 focus:ring-violet-500 focus:border-violet-500 font-normal w-auto [&_svg]:size-3.5"
              >
                <span className="text-slate-500 font-medium text-xs">Brands</span>
                <span className="bg-slate-100 text-slate-700 px-2 py-0.5 rounded-full text-[11px] font-semibold tracking-wide max-w-[120px] truncate">
                  {selectedBrandKey === "all"
                    ? `All (${brandsList.length})`
                    : brandsList.find((b) => `${b.BrandName}|${b.Fruns}` === selectedBrandKey)?.BrandName ?? "Select Brand…"}
                </span>
                <ChevronsUpDown className="size-3.5 shrink-0 opacity-50" />
              </Button>
            </PopoverTrigger>
            <PopoverContent className="w-60 p-0 shadow-md border-slate-200/80" align="start">
              <Command>
                <CommandInput placeholder="Search brand…" className="text-xs" />
                <CommandList>
                  <CommandEmpty className="text-xs text-slate-500 py-3">No brand found.</CommandEmpty>
                  <CommandGroup>
                    <CommandItem
                      value="all"
                      className="text-xs font-normal text-slate-700 dark:text-slate-200 cursor-pointer"
                      onSelect={() => {
                        if (hasUnsavedChanges) { toast.error("You have unsaved changes. Please save or discard them before changing filters."); return; }
                        setSelectedBrandKey("all");
                        setPage(1);
                        setBrandComboOpen(false);
                      }}
                    >
                      <Check className={cn("mr-2 size-3.5 text-primary", selectedBrandKey === "all" ? "opacity-100" : "opacity-0")} />
                      <span>All Brands ({brandsList.length})</span>
                    </CommandItem>
                    {brandsList.map((b) => {
                      const key = `${b.BrandName}|${b.Fruns}`;
                      const label = b.BrandName || "Unknown Brand";
                      return (
                        <CommandItem
                          key={key}
                          value={label}
                          className="text-xs font-normal text-slate-700 dark:text-slate-200 cursor-pointer"
                          onSelect={() => {
                            if (hasUnsavedChanges) { toast.error("You have unsaved changes. Please save or discard them before changing filters."); return; }
                            setSelectedBrandKey(key);
                            setPage(1);
                            setBrandComboOpen(false);
                          }}
                        >
                          <Check className={cn("mr-2 size-3.5 text-primary", selectedBrandKey === key ? "opacity-100" : "opacity-0")} />
                          <span>{label} ({b.Count})</span>
                        </CommandItem>
                      );
                    })}
                  </CommandGroup>
                </CommandList>
              </Command>
            </PopoverContent>
          </Popover>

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
        </div>
      </div>




      {/* Apply confirmation modal */}
      {applyConfirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="bg-white rounded-md shadow-2xl w-full max-w-lg overflow-hidden flex flex-col max-h-[90vh]">
            <div className="flex items-start gap-4 px-6 pt-6 pb-4 shrink-0">
              <div className="size-11 rounded-full bg-amber-100 flex items-center justify-center shrink-0 mt-0.5">
                <TriangleAlert className="size-5 text-amber-600" />
              </div>
              <div>
                <h3 className="font-bold text-foreground text-lg leading-tight">Apply records to database?</h3>
                <p className="text-sm text-muted-foreground mt-1">
                  This will write all approved records to the live database. This action cannot be undone.
                </p>
              </div>
            </div>
            <div className="px-6 pb-4 space-y-4 flex-1 min-h-0 overflow-y-auto">
              <div className="grid grid-cols-2 gap-3">
                <div className="bg-green-50 border border-green-200 rounded-xl p-4 text-center">
                  <div className="text-3xl font-bold text-green-700">{projectReadyToApply.toLocaleString()}</div>
                  <div className="text-xs font-medium text-green-600 mt-1">Ready to Apply</div>
                  <div className="text-xs text-green-500 mt-0.5">
                    {applyOption === "all" ? "approved records" : "matching selected filters"}
                  </div>
                </div>
                <div className={`border rounded-xl p-4 text-center ${projectWillBeSkipped > 0 ? "bg-amber-50 border-amber-200" : "bg-muted/50 border-border"}`}>
                  <div className={`text-3xl font-bold ${projectWillBeSkipped > 0 ? "text-amber-600" : "text-muted-foreground"}`}>
                    {projectWillBeSkipped.toLocaleString()}
                  </div>
                  <div className={`text-xs font-medium mt-1 ${projectWillBeSkipped > 0 ? "text-amber-600" : "text-muted-foreground"}`}>Will Be Skipped</div>
                  <div className={`text-xs mt-0.5 ${projectWillBeSkipped > 0 ? "text-amber-500" : "text-muted-foreground"}`}>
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
                      {(OUTCOME_CHECKBOXES[fileType] ?? []).map((item) => (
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
                  {brandsList.length > 0 && (
                    <div className="space-y-2 border-t border-border pt-3">
                      <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">Filter by Brand</span>
                      <p className="text-xs text-muted-foreground">Leave all unchecked to include all brands.</p>
                      <div className="grid grid-cols-2 gap-2 mt-1 max-h-40 overflow-y-auto pr-1 custom-scrollbar">
                        {brandsList.map((b) => {
                          const key = `${b.BrandName}|${b.Fruns}`;
                          const label = b.BrandName || "Unknown Brand";
                          return (
                            <label key={key} className="flex items-center gap-2 text-sm cursor-pointer select-none py-0.5">
                              <input
                                type="checkbox"
                                checked={selectedBrands.includes(key)}
                                onChange={(e) => {
                                  if (e.target.checked) {
                                    setSelectedBrands([...selectedBrands, key]);
                                  } else {
                                    setSelectedBrands(selectedBrands.filter((x) => x !== key));
                                  }
                                }}
                                className="h-4 w-4 accent-primary rounded shrink-0"
                              />
                              <span className="truncate">{label}</span>
                            </label>
                          );
                        })}
                      </div>
                    </div>
                  )}
                  <div className="space-y-2 border-t border-border pt-3">
                    <span className="text-xs font-semibold text-muted-foreground uppercase tracking-wider">Filter by Score</span>
                    <p className="text-xs text-muted-foreground">Leave a score blank to ignore it. All filled scores must match.</p>
                    <div className="mt-1">
                      <ScoreFilterFields value={selectedScoreFilters} onChange={setSelectedScoreFilters} />
                    </div>
                  </div>
                </div>
              )}

              {projectWillBeSkipped > 0 && (
                <div className="flex items-start gap-2.5 text-sm text-amber-700 bg-amber-50 border border-amber-200 rounded-xl px-4 py-3">
                  <TriangleAlert className="size-4 shrink-0 mt-0.5" />
                  <span>
                    <strong>{projectWillBeSkipped}</strong> record{projectWillBeSkipped !== 1 ? "s" : ""} will be skipped during this apply (
                    {pending > 0 ? `${pending} pending review` : ""}
                    {pending > 0 && projectUnselectedApproved > 0 ? " + " : ""}
                    {projectUnselectedApproved > 0 ? `${projectUnselectedApproved} unselected approved` : ""}
                    ).
                  </span>
                </div>
              )}
            </div>
            <div className="flex gap-3 px-6 py-4 border-t border-border justify-end shrink-0">
              <Button variant="outline" className="h-10 px-5 text-sm" onClick={() => { setApplyConfirmOpen(false); setSelectedOutcomes([]); setSelectedMatchTypes([]); setSelectedScoreFilters([]); setApplyOption("filtered"); }}>
                Cancel
              </Button>
              <Button
                className="h-10 px-6 text-sm bg-primary hover:bg-primary/90 text-white"
                onClick={() => {
                  if (applyOption === "filtered" && selectedOutcomes.length === 0 && selectedMatchTypes.length === 0 && selectedBrands.length === 0 && selectedScoreFilters.length === 0) {
                    toast.error("Please select at least one outcome, match type, brand or score filter to apply.");
                    return;
                  }
                  setApplyFinalConfirmOpen(true);
                }}
              >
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

      {/* Refresh confirmation modal */}
      {refreshConfirmOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 animate-in fade-in duration-200">
          <div className="bg-white rounded-md shadow-2xl w-full max-w-md overflow-hidden animate-in zoom-in-95 duration-200">
            <div className="flex items-start gap-4 px-6 pt-6 pb-4">
              <div className="size-11 rounded-full bg-red-100 flex items-center justify-center shrink-0 mt-0.5 animate-pulse">
                <TriangleAlert className="size-5 text-red-600" />
              </div>
              <div className="flex-1">
                <h3 className="font-bold text-foreground text-lg leading-tight">Refresh Matching?</h3>
                <p className="text-sm text-muted-foreground mt-2">
                  {project && project.AppliedCount > 0 ? (
                    `This project has already applied ${project.AppliedCount} record(s) to the production database. These applied records will be preserved. Refreshing will delete all other current matching records, reviews, and edits, and rerun matching for the remaining unapplied records.`
                  ) : (
                    "This will delete all current matching records, reviews, and edits for this project and rerun matching against the live version of the database."
                  )}
                </p>
                <div className="text-xs text-red-600 font-semibold mt-3 bg-red-50 border border-red-100 rounded-lg p-2.5">
                  {project && project.AppliedCount > 0 ? (
                    "Warning: All approved, rejected, and edited changes for unapplied records will be permanently lost. This action cannot be undone."
                  ) : (
                    "Warning: All approved, rejected, and edited changes will be permanently lost. This action cannot be undone."
                  )}
                </div>
              </div>
            </div>
            <div className="flex items-center justify-end gap-2 px-6 py-4 bg-muted/30 border-t border-border/50">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setRefreshConfirmOpen(false)}
                className="h-9 px-4 cursor-pointer"
              >
                Cancel
              </Button>
              <Button
                className="h-9 px-4 cursor-pointer gap-1.5 bg-red-600 hover:bg-red-700 text-white border-0"
                onClick={() => {
                  setRefreshConfirmOpen(false);
                  handleRefreshMatching();
                }}
              >
                <RefreshCw className="size-3.5" />
                {project && project.AppliedCount > 0 ? "Yes, Reprocess Unapplied" : "Yes, Reset & Refresh"}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Records grid */}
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
        subType={fileType === FILE_TYPES.partial_update ? (project?.SubType ?? undefined) : undefined}
        projectId={projectId}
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
            fetchRecords(page, subTypeRef.current);
          }
          if (projectId) importService.getProject(projectId).then(setProject).catch(() => { });
        }}
        sortField={sortField}
        sortDir={sortDir}
        onSortRequested={handleSortRequested}
        excludeApproved={excludeApproved}
        onExcludeApprovedChange={setExcludeApproved}
        excludeApplied={excludeApplied}
        onExcludeAppliedChange={setExcludeApplied}
        hideDbOnly={true}
      />
    </div>
  );
}
