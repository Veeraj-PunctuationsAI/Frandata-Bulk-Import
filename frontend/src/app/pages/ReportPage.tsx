import { useEffect, useRef, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Input } from "../components/ui/input";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "../components/ui/select";
import {
  Table, TableBody, TableCell, TableHead, TableHeader, TableRow,
} from "../components/ui/table";
import { Download, FileSpreadsheet, Loader2, Mail, Phone, RefreshCw, Search, ChevronLeft, ChevronRight, Eye, Copy, Check } from "lucide-react";
import { auditService } from "../services/auditService";
import { ReportData, AuditLog } from "../types";
import ReportStats from "../components/report/ReportStats";
import ReportCharts from "../components/report/ReportCharts";

export default function ReportPage() {
  const [report, setReport] = useState<ReportData | null>(null);
  const [logs, setLogs] = useState<AuditLog[]>([]);
  const logsRequestSeq = useRef(0);
  const [loading, setLoading] = useState(true);
  const [logsLoading, setLogsLoading] = useState(true);


  const [activeTab, setActiveTab] = useState<"entity" | "system">("entity");

  // Snapshot modal state
  const [selectedSnapshot, setSelectedSnapshot] = useState<{ title?: string; label: string; data: any } | null>(null);
  const [copied, setCopied] = useState(false);

  // System logs state
  const [systemLogs, setSystemLogs] = useState<import("../types").SystemLog[]>([]);
  const systemLogsRequestSeq = useRef(0);
  const [systemLogsLoading, setSystemLogsLoading] = useState(true);
  const [systemSearchVal, setSystemSearchVal] = useState("");
  const [debouncedSystemSearch, setDebouncedSystemSearch] = useState("");
  const [levelFilter, setLevelFilter] = useState("all");
  const [systemCurrentPage, setSystemCurrentPage] = useState(1);
  const [totalSystemLogs, setTotalSystemLogs] = useState(0);

  const [searchVal, setSearchVal] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [actionFilter, setActionFilter] = useState("all");
  const [availableActions, setAvailableActions] = useState<string[]>([]);
  const [currentPage, setCurrentPage] = useState(1);
  const [totalLogs, setTotalLogs] = useState(0);
  const itemsPerPage = 10;

  // Logs date range: defaults to last 7 days, max 30-day span. Shared shape/limits
  // for both Audit Logs and System Logs tabs.
  const LOG_DEFAULT_RANGE_DAYS = 7;
  const LOG_MAX_RANGE_DAYS = 30;
  const logsToday = new Date().toISOString().slice(0, 10);
  const logsDefaultFrom = new Date(Date.now() - (LOG_DEFAULT_RANGE_DAYS - 1) * 86400000).toISOString().slice(0, 10);
  const [logDateFrom, setLogDateFrom] = useState<string>(logsDefaultFrom);
  const [logDateTo, setLogDateTo] = useState<string>(logsToday);
  const parseLogDate = (s: string) => new Date(`${s}T12:00:00`);
  const logDateRangeError = logDateFrom && logDateTo
    ? (parseLogDate(logDateTo) < parseLogDate(logDateFrom)
        ? "End date must be on or after start date"
        : ((parseLogDate(logDateTo).getTime() - parseLogDate(logDateFrom).getTime()) / 86400000 + 1) > LOG_MAX_RANGE_DAYS
          ? `Date range cannot exceed ${LOG_MAX_RANGE_DAYS} days`
          : "")
    : "";

  // Fruns filter: only fires once a complete 5-digit Fruns is entered.
  const [frunsInput, setFrunsInput] = useState("");
  const [frunsFilter, setFrunsFilter] = useState<number | undefined>(undefined);
  useEffect(() => {
    const timer = setTimeout(() => {
      const trimmed = frunsInput.trim();
      const next = /^\d{5}$/.test(trimmed) ? Number(trimmed) : undefined;
      setFrunsFilter(next);
      setCurrentPage(1);
    }, 400);
    return () => clearTimeout(timer);
  }, [frunsInput]);
  const [coveragePage, setCoveragePage] = useState(1);
  const [coverageRows, setCoverageRows] = useState<import("../types").LiveUnitContactRow[]>([]);
  const [coverageLoading, setCoverageLoading] = useState(true);
  const [totalCoverage, setTotalCoverage] = useState(0);
  const coverageItemsPerPage = 5;

  // Debounce search input by 400ms
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchVal.trim());
      setCurrentPage(1);
    }, 400);
    return () => clearTimeout(timer);
  }, [searchVal]);

  // Debounce system search input by 400ms
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSystemSearch(systemSearchVal.trim());
      setSystemCurrentPage(1);
    }, 400);
    return () => clearTimeout(timer);
  }, [systemSearchVal]);

  const getLogDetails = (log: any) => {
    if (log.Action === "setting_change") {
      const changesList = Array.isArray(log.Changes) ? log.Changes : [];
      const changeStr = changesList
        .map((c: any) => `'${c.field}' from "${c.old_value}" to "${c.new_value}"`)
        .join(", ");
      return `Setting '${log.RecordId}' updated${changeStr ? `: ${changeStr}` : ""}`;
    }
    if (log.Action === "refresh_matching") {
      return `Matching refreshed for project: ${log.ProjectId || log.RecordId}`;
    }
    // Handle DELETE actions with full snapshot data (PascalCase keys)
    if (log.Action === "DELETE" && log.SnapshotBefore) {
      const snap = log.SnapshotBefore;
      const entityType = snap.EntityType || log.EntityType || "Record";
      const parts: string[] = [];

      if (entityType === "Unit") {
        if (snap.UnitStoreId) parts.push(`Unit #${snap.UnitStoreId}`);
        if (snap.UnitCompanyName) parts.push(`Company: ${snap.UnitCompanyName}`);
        if (snap.BrandName) parts.push(`Brand: ${snap.BrandName}`);
        if (snap.UnitEmail) parts.push(`Email: ${snap.UnitEmail}`);
        if (snap.UnitPhone) parts.push(`Phone: ${snap.UnitPhone}`);
        const addrStr = [snap.Address1, snap.Address2, snap.City, snap.State, snap.Zip].filter(Boolean).join(", ");
        if (addrStr) parts.push(`Address: ${addrStr}`);
        if (snap.FranchiseeName) parts.push(`Franchisee: ${snap.FranchiseeName}${snap.FranchiseeNum ? ` (#${snap.FranchiseeNum})` : ""}`);
        return `Deleted Unit ID ${snap.UnitId ?? log.EntityId} — ${parts.join(" | ")}`;
      }

      if (entityType === "FranchiseeOffice" || entityType === "Office") {
        if (snap.IsHQ != null) parts.push(snap.IsHQ ? "Is HQ: Yes" : "Is HQ: No");
        const addrStr = [snap.HQAddress1, snap.HQAddress2, snap.HQCity, snap.HQState, snap.HQZip].filter(Boolean).join(", ");
        if (addrStr) parts.push(`Address: ${addrStr}`);
        if (snap.FranchiseeName) parts.push(`Franchisee: ${snap.FranchiseeName}${snap.FranchiseeNum ? ` (#${snap.FranchiseeNum})` : ""}`);
        return `Deleted Office ID ${snap.OfficeId ?? log.EntityId} — ${parts.join(" | ")}`;
      }

      if (entityType === "Contact") {
        if (snap.ContactName) parts.push(`Name: ${snap.ContactName}`);
        if (snap.ContactTitle) parts.push(`Title: ${snap.ContactTitle}`);
        if (snap.ContactEmail1) parts.push(`Email: ${snap.ContactEmail1}`);
        if (snap.ContactPhone1) parts.push(`Phone: ${snap.ContactPhone1}`);
        if (snap.Brands && snap.Brands.length > 0) parts.push(`Brands: ${snap.Brands.join(", ")}`);
        if (snap.FranchiseeName) parts.push(`Franchisee: ${snap.FranchiseeName}`);
        return `Deleted Contact ID ${snap.ContactId ?? log.EntityId} — ${parts.join(" | ")}`;
      }

      // Generic fallback
      return `Deleted ${entityType} ID ${log.EntityId}${log.BrandName ? ` (Brand: ${log.BrandName})` : ""}`;
    }
    let details = `Record ID: ${log.RecordId}`;
    if (log.ProjectId) {
      details += ` (Project: ${log.ProjectId})`;
    }
    if (log.Changes && Array.isArray(log.Changes) && log.Changes.length > 0) {
      details += ` | Edited fields: ${log.Changes.map((c: any) => c.field).join(", ")}`;
    }
    if (log.RejectionReason) {
      details += ` | Rejection Reason: ${log.RejectionReason}`;
    }
    return details;
  };

  const getActionBadgeColor = (action: string) => {
    switch (action.toUpperCase()) {
      case "SETTING_CHANGE":
        return "bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300";
      case "REFRESH_MATCHING":
        return "bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300";
      case "APPROVED":
      case "EDITED-APPROVED":
        return "bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-300";
      case "REJECTED":
        return "bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300";
      case "DELETE":
        return "bg-rose-100 text-rose-900 dark:bg-rose-900/30 dark:text-rose-200 font-bold border border-rose-300";
      default:
        return "bg-slate-100 text-slate-800 dark:bg-slate-800 dark:text-slate-300";
    }
  };


  const today = new Date().toISOString().slice(0, 10);
  const defaultFrom = new Date(new Date().setMonth(new Date().getMonth() - 2)).toISOString().slice(0, 10);
  const [dateFrom, setDateFrom] = useState<string>(defaultFrom);
  const [dateTo, setDateTo] = useState<string>(today);
  const [exportingReport, setExportingReport] = useState(false);
  const [exportingAppliedSummary, setExportingAppliedSummary] = useState(false);
  const [exportingComparison, setExportingComparison] = useState(false);

  // Parse YYYY-MM-DD as local noon to avoid UTC-offset shifting the date by ±1 day
  const parseLocalDate = (s: string) => new Date(`${s}T12:00:00`);
  const diffDays = dateFrom && dateTo
    ? (parseLocalDate(dateTo).getTime() - parseLocalDate(dateFrom).getTime()) /
    (1000 * 60 * 60 * 24)
    : 0;
  const dateRangeError =
    dateFrom && dateTo && parseLocalDate(dateTo) < parseLocalDate(dateFrom)
      ? "End date must be after start date"
      : diffDays > 62
        ? "Date range cannot exceed 2 months"
        : "";

  const comparisonDateRangeError =
    dateFrom && dateTo && parseLocalDate(dateTo) < parseLocalDate(dateFrom)
      ? "End date must be after start date"
      : diffDays > 1095
        ? "Date range cannot exceed 3 years"
        : "";

  const handleExportReport = async () => {
    setExportingReport(true);
    try {
      const blob = await auditService.exportReport(dateFrom || undefined, dateTo || undefined);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `import-report-${dateFrom ?? ""}-${dateTo ?? new Date().toISOString().slice(0, 10)}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      // silently fail
    } finally {
      setExportingReport(false);
    }
  };

  const handleExportAppliedSummary = async () => {
    setExportingAppliedSummary(true);
    try {
      const blob = await auditService.exportAppliedSummary(dateFrom || undefined, dateTo || undefined);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `applied-summary-report-${dateFrom ?? ""}-${dateTo ?? new Date().toISOString().slice(0, 10)}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      // silently fail
    } finally {
      setExportingAppliedSummary(false);
    }
  };

  const handleExportComparison = async () => {
    if (!dateFrom || !dateTo) return;
    setExportingComparison(true);
    try {
      const blob = await auditService.exportComparison(dateFrom, dateTo);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `brand-comparison-report-${dateFrom}-vs-${dateTo}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      // silently fail
    } finally {
      setExportingComparison(false);
    }
  };

  const loadReport = async () => {
    setLoading(true);
    try {
      const data = await auditService.getReport(dateFrom || undefined, dateTo || undefined);
      setReport(data);
    } catch {
      // silently fall back
    } finally {
      setLoading(false);
    }
  };

  const loadLogs = async (page: number, search: string, action: string, dateFromVal: string, dateToVal: string, frunsVal?: number) => {
    if (logDateRangeError) return;
    const requestId = ++logsRequestSeq.current;
    setLogsLoading(true);
    try {
      const skip = (page - 1) * itemsPerPage;
      const limit = itemsPerPage;
      const params: any = {
        skip,
        limit,
        date_from: dateFromVal,
        date_to: dateToVal,
      };
      if (search) {
        params.search = search;
      }
      if (action !== "all") {
        params.action = action;
      }
      if (frunsVal !== undefined) {
        params.fruns = frunsVal;
      }
      const data = await auditService.getLogsPaginated(params);
      if (requestId !== logsRequestSeq.current) return; // a newer request has since started; ignore stale response
      setLogs(data.Items);
      setTotalLogs(data.Total);
    } catch {
      // silently fall back
    } finally {
      if (requestId === logsRequestSeq.current) setLogsLoading(false);
    }
  };

  useEffect(() => {
    loadLogs(currentPage, debouncedSearch, actionFilter, logDateFrom, logDateTo, frunsFilter);
  }, [currentPage, debouncedSearch, actionFilter, logDateFrom, logDateTo, frunsFilter]);

  useEffect(() => {
    auditService.getLogActions().then(setAvailableActions).catch(() => {});
  }, []);

  const loadSystemLogs = async (page: number, search: string, level: string, dateFromVal: string, dateToVal: string) => {
    if (logDateRangeError) return;
    const requestId = ++systemLogsRequestSeq.current;
    setSystemLogsLoading(true);
    try {
      const skip = (page - 1) * itemsPerPage;
      const limit = itemsPerPage;
      const params: any = {
        skip,
        limit,
        date_from: dateFromVal,
        date_to: dateToVal,
      };
      if (search) {
        params.search = search;
      }
      if (level !== "all") {
        params.level = level;
      }
      const data = await auditService.getSystemLogsPaginated(params);
      if (requestId !== systemLogsRequestSeq.current) return; // a newer request has since started; ignore stale response
      setSystemLogs(data.Items);
      setTotalSystemLogs(data.Total);
    } catch {
      // silently fall back
    } finally {
      if (requestId === systemLogsRequestSeq.current) setSystemLogsLoading(false);
    }
  };

  useEffect(() => {
    loadSystemLogs(systemCurrentPage, debouncedSystemSearch, levelFilter, logDateFrom, logDateTo);
  }, [systemCurrentPage, debouncedSystemSearch, levelFilter, logDateFrom, logDateTo]);

  const getLevelBadgeColor = (level: string) => {
    switch (level.toUpperCase()) {
      case "INFO":
        return "bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300";
      case "WARNING":
        return "bg-amber-100 text-amber-800 dark:bg-amber-900/30 dark:text-amber-300";
      case "ERROR":
        return "bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-300";
      case "CRITICAL":
        return "bg-rose-200 text-rose-900 dark:bg-rose-950 dark:text-rose-200 font-bold";
      default:
        return "bg-slate-100 text-slate-800 dark:bg-slate-800 dark:text-slate-300";
    }
  };

  const loadCoverage = async (page: number) => {
    setCoverageLoading(true);
    try {
      const skip = (page - 1) * coverageItemsPerPage;
      const data = await auditService.getLiveUnitContactsPaginated({ skip, limit: coverageItemsPerPage });
      setCoverageRows(data.Items);
      setTotalCoverage(data.Total);
    } catch {
      // silently fall back
    } finally {
      setCoverageLoading(false);
    }
  };

  useEffect(() => {
    loadCoverage(coveragePage);
  }, [coveragePage]);

  // Re-fetch stats when date range changes (debounced 400ms)
  useEffect(() => {
    if (dateRangeError) return;
    const t = setTimeout(() => loadReport(), 400);
    return () => clearTimeout(t);
  }, [dateFrom, dateTo]);



  const formatActionLabel = (a: string) =>
    a.replace(/_/g, " ").replace(/-/g, " ").toLowerCase().replace(/\b\w/g, (c) => c.toUpperCase());

  const totalPages = Math.ceil(totalLogs / itemsPerPage);
  const paginatedLogs = logs;

  const totalSystemPages = Math.ceil(totalSystemLogs / itemsPerPage);
  const paginatedSystemLogs = systemLogs;

  const totalCoveragePages = Math.ceil(totalCoverage / coverageItemsPerPage);
  const paginatedCoverage = coverageRows;

  return (
    <div className="p-4 lg:p-8">
      <div className="w-full mx-auto space-y-6">

        {/* Header */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl lg:text-3xl font-bold text-foreground mb-1">Report</h1>
            <p className="text-sm text-muted-foreground">System-wide import statistics and audit logs.</p>
          </div>
          <div className="flex flex-col sm:flex-row gap-2 items-start sm:items-center">
            {/* Date range for report export */}
            <div className="flex items-center gap-1.5">
              <input
                type="date"
                value={dateFrom}
                max={dateTo || today}
                onChange={(e) => setDateFrom(e.target.value)}
                className="h-9 rounded-md border border-input bg-background px-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
              />
              <span className="text-muted-foreground text-sm">→</span>
              <input
                type="date"
                value={dateTo}
                min={dateFrom || undefined}
                max={today}
                onChange={(e) => setDateTo(e.target.value)}
                className="h-9 rounded-md border border-input bg-background px-2 text-sm text-foreground focus:outline-none focus:ring-2 focus:ring-ring"
              />
            </div>
            {dateRangeError && (
              <p className="text-xs text-destructive">{dateRangeError}</p>
            )}
            {comparisonDateRangeError && !dateRangeError && (
              <p className="text-xs text-destructive">{comparisonDateRangeError}</p>
            )}
            <div className="flex gap-2">
              <Button variant="outline" onClick={() => { loadReport(); loadLogs(currentPage, debouncedSearch, actionFilter); }} disabled={loading} className="gap-2">
                <RefreshCw className={`size-4 ${loading ? "animate-spin" : ""}`} />
                Refresh
              </Button>

              {/* <Button
                onClick={handleExportReport}
                disabled={exportingReport || !!dateRangeError}
                className="gap-2"
              >
                {exportingReport
                  ? <Loader2 className="size-4 animate-spin" />
                  : <FileSpreadsheet className="size-4" />}
                Export Report
              </Button> */}
              <Button
                onClick={handleExportAppliedSummary}
                disabled={exportingAppliedSummary || !!dateRangeError}
                className="gap-2"
              >
                {exportingAppliedSummary
                  ? <Loader2 className="size-4 animate-spin" />
                  : <FileSpreadsheet className="size-4" />}
                Export Applied Summary
              </Button>
              <Button
                onClick={handleExportComparison}
                disabled={exportingComparison || !dateFrom || !dateTo || !!comparisonDateRangeError}
                className="gap-2"
              >
                {exportingComparison
                  ? <Loader2 className="size-4 animate-spin" />
                  : <FileSpreadsheet className="size-4" />}
                Export Comparison Report
              </Button>
            </div>
          </div>
        </div>

        {/* Stats */}
        <ReportStats report={report} loading={loading} />

        {/* Charts */}
        {!loading && report && <ReportCharts report={report} />}

        {/* Live Unit contact coverage — sourced directly from live Unit + Brand DB tables */}
        {(coverageLoading || coverageRows.length > 0) && (
          <div className="rounded-xl border border-border bg-white dark:bg-background shadow-sm overflow-hidden mb-6">
            <div className="px-6 py-4 border-b border-border bg-white dark:bg-background">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div>
                  <h3 className="text-base font-bold text-foreground">Live Unit Contact Coverage</h3>
                  <p className="text-xs text-muted-foreground mt-1">
                    Counts sourced directly from the live{" "}
                    <span className="font-mono text-xs bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 rounded font-medium">Unit</span> and{" "}
                    <span className="font-mono text-xs bg-slate-100 dark:bg-slate-800 px-1.5 py-0.5 rounded font-medium">Brand</span> database tables.
                  </p>
                </div>
              </div>
            </div>
            <div className="p-0">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="bg-slate-50/80 dark:bg-slate-900/40 border-b border-border">
                      <th className="text-left pl-5 pr-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Brand</th>
                      <th className="text-left px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider">FRUNS</th>
                      <th className="px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider text-right">Email Coverage</th>
                      <th className="pr-5 pl-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider text-right">Phone Coverage</th>
                    </tr>
                  </thead>
                  <tbody>
                    {coverageLoading ? (
                      Array.from({ length: coverageItemsPerPage }).map((_, i) => (
                        <tr key={i} className="border-b border-border/50">
                          {Array.from({ length: 4 }).map((_, j) => (
                            <td key={j} className="py-3.5 px-4"><div className="h-4 bg-muted rounded animate-pulse" /></td>
                          ))}
                        </tr>
                      ))
                    ) : (
                      paginatedCoverage.map((b, idx) => (
                        <tr key={b.Fruns} className="hover:bg-slate-50/50 dark:hover:bg-slate-900/20 border-b border-border/50 transition-colors">
                          <td className="pl-5 pr-4 py-3.5 font-semibold text-foreground">{b.BrandName}</td>
                          <td className="px-4 py-3.5 font-mono text-xs text-muted-foreground tabular-nums">{b.Fruns}</td>
                          <td className="px-4 py-3.5 text-right">
                            <span className="tabular-nums font-semibold text-blue-600">
                              {b.UnitEmailCount.toLocaleString()}
                            </span>
                          </td>
                          <td className="pr-5 pl-4 py-3.5 text-right">
                            <span className="tabular-nums font-semibold text-teal-600">
                              {b.UnitPhoneCount.toLocaleString()}
                            </span>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>

              {/* Lower Pagination Controls for top table */}
              {!coverageLoading && totalCoverage > 0 && (
                <div className="flex items-center justify-between px-5 py-3 border-t border-border bg-white dark:bg-background">
                  <div>
                    <p className="text-xs text-muted-foreground">
                      Showing <span className="font-semibold text-foreground">{totalCoverage === 0 ? 0 : (coveragePage - 1) * coverageItemsPerPage + 1}</span> to{" "}
                      <span className="font-semibold text-foreground">
                        {Math.min(coveragePage * coverageItemsPerPage, totalCoverage)}
                      </span>{" "}
                      of <span className="font-semibold text-foreground">{totalCoverage}</span> entries
                    </p>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={coveragePage === 1}
                      onClick={() => setCoveragePage((p) => Math.max(1, p - 1))}
                      className="h-8 px-3 text-xs font-medium border-border hover:bg-slate-50 dark:hover:bg-slate-900 cursor-pointer disabled:opacity-50"
                    >
                      Previous
                    </Button>
                    <span className="text-xs text-muted-foreground px-1 font-medium">
                      Page {coveragePage} of {totalCoveragePages}
                    </span>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={coveragePage === totalCoveragePages}
                      onClick={() => setCoveragePage((p) => Math.min(totalCoveragePages, p + 1))}
                      className="h-8 px-3 text-xs font-medium border-border hover:bg-slate-50 dark:hover:bg-slate-900 cursor-pointer disabled:opacity-50"
                    >
                      Next
                    </Button>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
        {/* Switch wise logs table */}
        <div className="rounded-xl border border-border bg-white dark:bg-background shadow-sm overflow-hidden">
          <div className="px-6 py-4 border-b border-border bg-white dark:bg-background">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
              <div className="flex items-center gap-6">
                <button
                  onClick={() => setActiveTab("entity")}
                  className={`text-base font-bold pb-1 border-b-2 transition-all cursor-pointer ${
                    activeTab === "entity"
                      ? "border-primary text-foreground font-bold"
                      : "border-transparent text-muted-foreground hover:text-foreground"
                  }`}
                >
                  Audit Logs
                </button>
                <button
                  onClick={() => setActiveTab("system")}
                  className={`text-base font-bold pb-1 border-b-2 transition-all cursor-pointer ${
                    activeTab === "system"
                      ? "border-primary text-foreground font-bold"
                      : "border-transparent text-muted-foreground hover:text-foreground"
                  }`}
                >
                  System Logs
                </button>
              </div>

              {activeTab === "entity" ? (
                <div className="flex gap-2 flex-wrap items-center">
                  <div className="relative">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-4 text-muted-foreground" />
                    <Input
                      placeholder="Search logs..."
                      value={searchVal}
                      onChange={(e) => setSearchVal(e.target.value)}
                      className="pl-9 w-52 h-9 text-sm"
                    />
                  </div>
                  <Select value={actionFilter} onValueChange={(v) => { setActionFilter(v); setCurrentPage(1); }}>
                    <SelectTrigger className="w-44 h-9 text-sm"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="all">All Actions</SelectItem>
                      {availableActions.map((a) => (
                        <SelectItem key={a} value={a}>{formatActionLabel(a)}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <Input
                    placeholder="Fruns (5-digit id)"
                    value={frunsInput}
                    onChange={(e) => setFrunsInput(e.target.value.replace(/\D/g, "").slice(0, 5))}
                    inputMode="numeric"
                    className="w-36 h-9 text-sm"
                  />
                  <Input type="date" value={logDateFrom} max={logDateTo} onChange={(e) => { setLogDateFrom(e.target.value); setCurrentPage(1); }} className="h-9 text-sm w-[150px]" />
                  <span className="text-xs text-muted-foreground">to</span>
                  <Input type="date" value={logDateTo} min={logDateFrom} max={logsToday} onChange={(e) => { setLogDateTo(e.target.value); setCurrentPage(1); }} className="h-9 text-sm w-[150px]" />
                </div>
              ) : (
                <div className="flex gap-2 flex-wrap items-center">
                  <div className="relative">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-4 text-muted-foreground" />
                    <Input
                      placeholder="Search system logs..."
                      value={systemSearchVal}
                      onChange={(e) => setSystemSearchVal(e.target.value)}
                      className="pl-9 w-52 h-9 text-sm"
                    />
                  </div>
                  <Select value={levelFilter} onValueChange={(v) => { setLevelFilter(v); setSystemCurrentPage(1); }}>
                    <SelectTrigger className="w-40 h-9 text-sm"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="all">All Levels</SelectItem>
                      <SelectItem value="INFO">INFO</SelectItem>
                      <SelectItem value="WARNING">WARNING</SelectItem>
                      <SelectItem value="ERROR">ERROR</SelectItem>
                      <SelectItem value="CRITICAL">CRITICAL</SelectItem>
                    </SelectContent>
                  </Select>
                  <Input type="date" value={logDateFrom} max={logDateTo} onChange={(e) => { setLogDateFrom(e.target.value); setSystemCurrentPage(1); }} className="h-9 text-sm w-[150px]" />
                  <span className="text-xs text-muted-foreground">to</span>
                  <Input type="date" value={logDateTo} min={logDateFrom} max={logsToday} onChange={(e) => { setLogDateTo(e.target.value); setSystemCurrentPage(1); }} className="h-9 text-sm w-[150px]" />
                </div>
              )}
            </div>
            {logDateRangeError && (
              <p className="text-xs text-red-600 mt-2">{logDateRangeError}</p>
            )}
          </div>

          <div className="p-0">
            {activeTab === "entity" ? (
              <>
                <div className="overflow-x-auto relative">
                  {logsLoading && paginatedLogs.length > 0 && (
                    <div className="absolute inset-0 z-10 bg-white/60 dark:bg-background/60 flex items-start justify-center pt-10">
                      <Loader2 className="size-6 animate-spin text-primary" />
                    </div>
                  )}
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="bg-slate-50/80 dark:bg-slate-900/40 border-b border-border">
                        <th className="text-left pl-5 pr-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider w-[180px]">Timestamp</th>
                        <th className="text-left px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider w-[200px]">User</th>
                        <th className="text-left px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider w-[150px]">Action</th>
                        <th className="text-left px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider w-[110px]">Type</th>
                        <th className="text-left px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider w-[90px]">Fruns</th>
                        <th className="text-left px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Target</th>
                        <th className="pr-5 pl-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider text-right w-[150px]">Snapshot</th>
                      </tr>
                    </thead>
                      <tbody>
                        {logsLoading && paginatedLogs.length === 0 ? (
                          Array.from({ length: 6 }).map((_, i) => (
                            <tr key={i} className="border-b border-border/50">
                              {Array.from({ length: 7 }).map((_, j) => (
                                <td key={j} className="py-3.5 px-4"><div className="h-4 bg-muted rounded animate-pulse" /></td>
                              ))}
                            </tr>
                          ))
                        ) : paginatedLogs.length > 0 ? (
                          paginatedLogs.map((log, idx) => (
                            <tr key={log.Id} className="hover:bg-slate-50/50 dark:hover:bg-slate-900/20 border-b border-border/50 transition-colors">
                              <td className="pl-5 pr-4 py-3.5 text-sm text-muted-foreground whitespace-nowrap tabular-nums">
                                {new Date(log.Timestamp).toLocaleString()}
                              </td>
                              <td className="px-4 py-3.5 text-sm font-semibold text-foreground">
                                {log.UserName ?? log.UserEmail ?? "—"}
                              </td>
                              <td className="px-4 py-3.5">
                                <span className={`text-[11px] px-2.5 py-1 rounded-full font-semibold ${getActionBadgeColor(log.Action)}`}>
                                  {log.Action.replace("_", " ").replace("-", " ")}
                                </span>
                              </td>
                              <td className="px-4 py-3.5 text-sm text-muted-foreground whitespace-nowrap">
                                {log.EntityType ?? "—"}
                              </td>
                              <td className="px-4 py-3.5 text-sm text-muted-foreground whitespace-nowrap tabular-nums">
                                {log.Fruns ?? "—"}
                              </td>
                              <td className="px-4 py-3.5 text-sm text-muted-foreground">
                                {log.EntityType === "Franchisee" && log.FranchiseeId
                                  ? `Franchisee ID: ${log.FranchiseeId}`
                                  : log.Address
                                    ? log.Address
                                    : log.EntityId
                                      ? `${log.EntityType ?? "Entity"} ID: ${log.EntityId}`
                                      : "—"}
                              </td>
                              <td className="pr-5 pl-4 py-3.5 text-right">
                                {(() => {
                                  const snapshotData = log.SnapshotAfter || log.SnapshotBefore || (log.Changes && log.Changes.length > 0 ? log.Changes : null);
                                  if (!snapshotData) return <span className="text-xs text-muted-foreground">—</span>;

                                  const actionUpper = log.Action.toUpperCase();
                                  let btnLabel = "View Data";
                                  let modalTitle = "Record Details";
                                  if (actionUpper === "DELETE") {
                                    btnLabel = "View Data";
                                    modalTitle = "Deleted Record Snapshot";
                                  } else if (actionUpper === "INSERT") {
                                    btnLabel = "View Data";
                                    modalTitle = "Inserted Record Data";
                                  } else if (actionUpper === "UPDATE") {
                                    btnLabel = "View Changes";
                                    modalTitle = "Updated Field Changes";
                                  }

                                  const labelText = [
                                    log.EntityType ? `${log.EntityType} ID: ${log.EntityId || log.RecordId}` : `Record ID: ${log.EntityId || log.RecordId || log.Id}`,
                                    log.BrandName ? `Brand: ${log.BrandName}` : null,
                                    log.Timestamp ? `Date: ${new Date(log.Timestamp).toLocaleString()}` : null,
                                  ].filter(Boolean).join(" | ");

                                  return (
                                    <Button
                                      variant="outline"
                                      size="sm"
                                      title={`View ${modalTitle.toLowerCase()}`}
                                      className="h-7 px-2.5 text-xs shrink-0 inline-flex items-center gap-1 hover:bg-slate-50 dark:hover:bg-slate-900 border border-border cursor-pointer font-medium"
                                      onClick={() => setSelectedSnapshot({
                                        title: modalTitle,
                                        label: labelText,
                                        data: snapshotData
                                      })}
                                    >
                                      <Eye className="size-3.5 text-slate-500" />
                                      {btnLabel}
                                    </Button>
                                  );
                                })()}
                              </td>
                          </tr>
                        ))
                      ) : (
                        <tr>
                          <td colSpan={7} className="text-center text-muted-foreground py-12">
                            No logs found.
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>

                {!logsLoading && totalLogs > 0 && (
                  <div className="flex items-center justify-between px-5 py-3 border-t border-border bg-white dark:bg-background">
                    <div>
                      <p className="text-xs text-muted-foreground">
                        Showing <span className="font-semibold text-foreground">{totalLogs === 0 ? 0 : (currentPage - 1) * itemsPerPage + 1}</span> to{" "}
                        <span className="font-semibold text-foreground">
                          {Math.min(currentPage * itemsPerPage, totalLogs)}
                        </span>{" "}
                        of <span className="font-semibold text-foreground">{totalLogs}</span> entries
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={currentPage === 1}
                        onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                        className="h-8 px-3 text-xs font-medium border-border hover:bg-slate-50 dark:hover:bg-slate-900 cursor-pointer disabled:opacity-50"
                      >
                        Previous
                      </Button>
                      <span className="text-xs text-muted-foreground px-1 font-medium">
                        Page {currentPage} of {totalPages}
                      </span>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={currentPage === totalPages || totalPages === 0}
                        onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                        className="h-8 px-3 text-xs font-medium border-border hover:bg-slate-50 dark:hover:bg-slate-900 cursor-pointer disabled:opacity-50"
                      >
                        Next
                      </Button>
                    </div>
                  </div>
                )}
              </>
            ) : (
              <>
                <div className="overflow-x-auto relative">
                  {systemLogsLoading && paginatedSystemLogs.length > 0 && (
                    <div className="absolute inset-0 z-10 bg-white/60 dark:bg-background/60 flex items-start justify-center pt-10">
                      <Loader2 className="size-6 animate-spin text-primary" />
                    </div>
                  )}
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="bg-slate-50/80 dark:bg-slate-900/40 border-b border-border">
                        <th className="text-left pl-5 pr-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider w-[180px]">Timestamp</th>
                        <th className="text-left px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider w-[120px]">Level</th>
                        <th className="text-left px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider w-[150px]">Service</th>
                        <th className="text-left px-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider w-[180px]">Event Type</th>
                        <th className="text-left pr-5 pl-4 py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider">Message</th>
                      </tr>
                    </thead>
                    <tbody>
                      {systemLogsLoading && paginatedSystemLogs.length === 0 ? (
                        Array.from({ length: 6 }).map((_, i) => (
                          <tr key={i} className="border-b border-border/50">
                            {Array.from({ length: 5 }).map((_, j) => (
                              <td key={j} className="py-3.5 px-4"><div className="h-4 bg-muted rounded animate-pulse" /></td>
                            ))}
                          </tr>
                        ))
                      ) : paginatedSystemLogs.length > 0 ? (
                        paginatedSystemLogs.map((log, idx) => (
                          <tr key={log.Id} className="hover:bg-slate-50/50 dark:hover:bg-slate-900/20 border-b border-border/50 transition-colors">
                            <td className="pl-5 pr-4 py-3.5 text-sm text-muted-foreground whitespace-nowrap tabular-nums">
                              {new Date(log.Timestamp).toLocaleString()}
                            </td>
                            <td className="px-4 py-3.5">
                              <span className={`text-[11px] px-2.5 py-1 rounded-full font-semibold ${getLevelBadgeColor(log.Level)}`}>
                                {log.Level}
                              </span>
                            </td>
                            <td className="px-4 py-3.5 text-sm font-semibold text-foreground">
                              {log.Service}
                            </td>
                            <td className="px-4 py-3.5 text-sm text-muted-foreground font-medium">
                              {log.EventType}
                            </td>
                            <td className="pr-5 pl-4 py-3.5 text-sm text-muted-foreground break-all">
                              {log.Message}
                            </td>
                          </tr>
                        ))
                      ) : (
                        <tr>
                          <td colSpan={5} className="text-center text-muted-foreground py-12">
                            No system logs found.
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>

                {!systemLogsLoading && totalSystemLogs > 0 && (
                  <div className="flex items-center justify-between px-5 py-3 border-t border-border bg-white dark:bg-background">
                    <div>
                      <p className="text-xs text-muted-foreground">
                        Showing <span className="font-semibold text-foreground">{totalSystemLogs === 0 ? 0 : (systemCurrentPage - 1) * itemsPerPage + 1}</span> to{" "}
                        <span className="font-semibold text-foreground">
                          {Math.min(systemCurrentPage * itemsPerPage, totalSystemLogs)}
                        </span>{" "}
                        of <span className="font-semibold text-foreground">{totalSystemLogs}</span> entries
                      </p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={systemCurrentPage === 1}
                        onClick={() => setSystemCurrentPage((p) => Math.max(1, p - 1))}
                        className="h-8 px-3 text-xs font-medium border-border hover:bg-slate-50 dark:hover:bg-slate-900 cursor-pointer disabled:opacity-50"
                      >
                        Previous
                      </Button>
                      <span className="text-xs text-muted-foreground px-1 font-medium">
                        Page {systemCurrentPage} of {totalSystemPages}
                      </span>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={systemCurrentPage === totalSystemPages || totalSystemPages === 0}
                        onClick={() => setSystemCurrentPage((p) => Math.min(totalSystemPages, p + 1))}
                        className="h-8 px-3 text-xs font-medium border-border hover:bg-slate-50 dark:hover:bg-slate-900 cursor-pointer disabled:opacity-50"
                      >
                        Next
                      </Button>
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        </div>

      </div>
      {/* JSON Snapshot Viewer Modal */}
      {selectedSnapshot && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 animate-in fade-in duration-200">
          <div className="bg-card text-card-foreground rounded-2xl shadow-2xl w-full max-w-2xl overflow-hidden border border-border flex flex-col max-h-[85vh] animate-in zoom-in-95 duration-200">
            {/* Header */}
            <div className="flex items-center justify-between px-6 py-4 border-b border-border bg-muted/20">
              <div>
                <h3 className="font-bold text-foreground text-base">{selectedSnapshot.title || "Record Details"}</h3>
                <p className="text-xs text-muted-foreground mt-0.5">{selectedSnapshot.label}</p>
              </div>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  navigator.clipboard.writeText(JSON.stringify(selectedSnapshot.data, null, 2));
                  setCopied(true);
                  setTimeout(() => setCopied(false), 2000);
                }}
                className="h-8 px-3 text-xs flex items-center gap-1.5 hover:bg-muted font-medium cursor-pointer"
              >
                {copied ? (
                  <>
                    <Check className="size-3.5 text-green-600 animate-in zoom-in duration-200" />
                    <span className="text-green-600 font-semibold">Copied!</span>
                  </>
                ) : (
                  <>
                    <Copy className="size-3.5 text-muted-foreground" />
                    <span>Copy JSON</span>
                  </>
                )}
              </Button>
            </div>
            {/* Code Body */}
            <div className="p-6 overflow-y-auto flex-1 bg-muted/40 font-mono text-xs leading-relaxed text-foreground select-text">
              <pre className="whitespace-pre-wrap break-all p-4 bg-background border border-border rounded-xl max-h-[50vh] overflow-y-auto select-text font-mono text-[11px] leading-5 shadow-inner">
                {JSON.stringify(selectedSnapshot.data, null, 2)}
              </pre>
            </div>
            {/* Footer */}
            <div className="flex justify-end px-6 py-4 border-t border-border bg-muted/20">
              <Button className="h-9 px-5 text-sm cursor-pointer" onClick={() => setSelectedSnapshot(null)}>
                Close
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}