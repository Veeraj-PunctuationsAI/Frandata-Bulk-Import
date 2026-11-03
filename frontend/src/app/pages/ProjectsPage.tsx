import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router";
import { Input } from "../components/ui/input";
import { Button } from "../components/ui/button";
import { useNavigate } from "react-router";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "../components/ui/select";
import {
  Table, TableBody, TableCell, TableHead, TableHeader, TableRow,
} from "../components/ui/table";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter,
} from "../components/ui/dialog";
import { Search, RefreshCw, FileText, Trash2, AlertTriangle, Download, Loader2, ChevronUp, ChevronDown, ChevronsUpDown } from "lucide-react";
import { importService } from "../services/importService";
import { FileType, ProjectResponse } from "../types";
import { useImportJobStore } from "../store/uiStore";
import { useAuthStore } from "../store/authStore";
import { SUB_TYPE_LABEL, STATUS_STYLE, FILE_TYPE_OPTIONS, FILE_TYPE_LABEL } from "../constants/records";
import { toast } from "sonner";

const PAGE_SIZE = 10;

type SortDir = "asc" | "desc";
type SortKey = "FileName" | "Status" | "TotalRows" | "ApprovedCount" | "PendingCount" | "AppliedCount" | "ArchivedCount" | "CreatedAt";

export default function ProjectsPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const hasRole = useAuthStore((s) => s.hasRole);

  const [projects, setProjects] = useState<ProjectResponse[]>([]);
  const [total, setTotal]       = useState(0);
  const [page, setPage]         = useState(0);
  const [search, setSearch]     = useState("");
  const [fileType, setFileType] = useState(searchParams.get("fileType") ?? "all");
  const [status, setStatus]     = useState(searchParams.get("status") ?? "");
  const [sortBy, setSortBy]     = useState<SortKey>("CreatedAt");
  const [sortDir, setSortDir]   = useState<SortDir>("desc");
  const [loading, setLoading]       = useState(true);
  const [deleting, setDeleting]     = useState<string | null>(null);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [confirmProject, setConfirmProject] = useState<ProjectResponse | null>(null);
  const searchTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const handleDownload = async (proj: ProjectResponse) => {
    setDownloading(proj.ProjectId);
    try {
      const { url, filename } = await importService.downloadProjectFile(proj.ProjectId);
      if (url.startsWith("https")){
        window.open(url, "_blank", "noopener,noreferrer");
      }else{
        const blob = await importService.downloadFileByUrl(url);
        const objectUrl = window.URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = objectUrl;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        window.URL.revokeObjectURL(objectUrl);
        document.body.removeChild(a);
      }
      toast.success("Download started.");
    } catch {
      toast.error("Failed to download project file.");
    } finally {
      setDownloading(null);
    }
  };
  

  const handleDelete = async () => {
    if (!confirmProject) return;
    setDeleting(confirmProject.ProjectId);
    setConfirmProject(null);
    try {
      const res = await importService.deleteProject(confirmProject.ProjectId);
      
      // Register in job store to start tracking progress automatically
      useImportJobStore.getState().setImportJob({
        taskId: res.TaskId,
        projectId: res.ProjectId,
        fileName: confirmProject.FileName,
        taskType: "delete",
        status: "processing",
        progress: { current: 0, total: 100, percent: 0, stage: "Starting deletion..." }
      });

      toast.success("Project deletion started in background.");
      load(page, search, fileType, status, sortBy, sortDir);
    } catch {
      // axios interceptor already shows error toast
    } finally {
      setDeleting(null);
    }
  };

  const load = async (p: number, q: string, ft: string, st: string, sb: SortKey, sd: SortDir) => {
    setLoading(true);
    try {
      const data = await importService.listProjects(p * PAGE_SIZE, PAGE_SIZE, {
        file_type: ft !== "all" ? (ft as FileType) : undefined,
        status: st || undefined,
        search: q || undefined,
        sort_by: sb,
        sort_dir: sd,
      });
      setProjects(data.Items ?? []);
      setTotal(data.Total ?? 0);
    } catch {
      setProjects([]); setTotal(0);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { load(page, search.trim(), fileType, status, sortBy, sortDir); }, [page, fileType, status, sortBy, sortDir]); // eslint-disable-line react-hooks/exhaustive-deps

  const lastJobCompletedAt = useImportJobStore((s) => s.lastJobCompletedAt);
  useEffect(() => { if (lastJobCompletedAt) load(page, search.trim(), fileType, status, sortBy, sortDir); }, [lastJobCompletedAt]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleSearch = (value: string) => {
    setSearch(value);
    if (searchTimer.current) clearTimeout(searchTimer.current);
    searchTimer.current = setTimeout(() => { setPage(0); load(0, value.trim(), fileType, status, sortBy, sortDir); }, 300);
  };

  const handleSort = (col: SortKey) => {
    const newDir: SortDir = sortBy === col && sortDir === "asc" ? "desc" : "asc";
    setSortBy(col);
    setSortDir(newDir);
    setPage(0);
  };

  const ColHeader = ({ col, label, className = "", align = "left" }: { col: SortKey; label: string; className?: string; align?: "left" | "right" }) => {
    return (
      <TableHead
        className={`select-none cursor-pointer hover:bg-muted/50 transition-colors ${className}`}
        onClick={() => handleSort(col)}
      >
        <div className={`flex items-center gap-1 ${align === "right" ? "justify-end" : "justify-start"}`}>
          {label}
          {sortBy === col ? (
            sortDir === "asc" ? <ChevronUp className="size-3.5 shrink-0" /> : <ChevronDown className="size-3.5 shrink-0" />
          ) : (
            <ChevronsUpDown className="size-3.5 shrink-0 opacity-40" />
          )}
        </div>
      </TableHead>
    );
  };

  return (
    <>
      <div className="flex-1 overflow-y-auto">
      <div className="p-6 lg:p-8 w-full space-y-6">

        {/* Page Header */}
        <div className="flex flex-wrap items-center gap-3">
          <div className="mr-auto">
            <h1 className="text-2xl lg:text-3xl font-bold text-foreground tracking-tight">Projects</h1>
            <p className="text-sm text-muted-foreground mt-0.5">
              {loading ? "Loading..." : `${total} project${total !== 1 ? "s" : ""}`}
            </p>
          </div>
          {/* Toolbar */}
          <div className="flex items-center gap-2 flex-wrap">
            <div className="relative">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-4 text-muted-foreground pointer-events-none" />
              <Input
                className="pl-9 w-52 h-9 text-sm"
                placeholder="Search projects..."
                value={search}
                onChange={(e) => handleSearch(e.target.value)}
              />
            </div>
            <Select value={fileType} onValueChange={(v) => { setFileType(v); setPage(0); }}>
              <SelectTrigger className="h-9 w-44 text-sm"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Types</SelectItem>
                {FILE_TYPE_OPTIONS.map((opt) => (
                  <SelectItem key={opt.value} value={opt.value}>{opt.label}</SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Select value={status || "all"} onValueChange={(v) => { setStatus(v === "all" ? "" : v); setPage(0); }}>
              <SelectTrigger className="h-9 w-40 text-sm"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">All Statuses</SelectItem>
                <SelectItem value="processing">Processing</SelectItem>
                <SelectItem value="review">Review</SelectItem>
                <SelectItem value="completed">Completed</SelectItem>
                <SelectItem value="failed">Failed</SelectItem>
              </SelectContent>
            </Select>
            <Button variant="outline" size="sm" onClick={() => load(page, search.trim(), fileType, status, sortBy, sortDir)} className="gap-1.5 h-9">
              <RefreshCw className="size-3.5" />
              Refresh
            </Button>
          </div>
        </div>

        {/* Table Card */}
        <div className="rounded-xl border border-border bg-white dark:bg-background shadow-sm overflow-hidden">
          <Table>
            <TableHeader>
              <TableRow className="bg-muted/40 dark:bg-muted/20 border-b border-border">
                <ColHeader col="FileName" label="File Name" className="w-[35%] py-3 pl-5 text-xs font-semibold text-muted-foreground uppercase tracking-wider" />
                <ColHeader col="Status" label="Status" className="py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider" />
                <ColHeader col="TotalRows" label="Total" className="text-right py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider" align="right" />
                <ColHeader col="PendingCount" label="Pending" className="text-right py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider" align="right" />
                <ColHeader col="ApprovedCount" label="Approved" className="text-right py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider" align="right" />
                <ColHeader col="AppliedCount" label="Applied" className="text-right py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider" align="right" />
                <ColHeader col="ArchivedCount" label="Archived" className="text-right py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider" align="right" />
                <ColHeader col="CreatedAt" label="Uploaded" className="text-right py-3 text-xs font-semibold text-muted-foreground uppercase tracking-wider" align="right" />
                <TableHead className="w-24 py-3 pr-4 text-right text-xs font-semibold text-muted-foreground uppercase tracking-wider">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {loading
                ? Array.from({ length: 6 }).map((_, i) => (
                    <TableRow key={i} className="border-b border-border/50">
                      {Array.from({ length: 9 }).map((_, j) => (
                        <TableCell key={j} className="py-4">
                          <div className="h-4 bg-muted rounded animate-pulse" />
                        </TableCell>
                      ))}
                    </TableRow>
                  ))
                : projects.length > 0
                  ? projects.map((proj) => {
                      const statusStyle = STATUS_STYLE[proj.Status] ?? "bg-slate-100 text-slate-500";
                      const statusLabel = proj.Status.charAt(0).toUpperCase() + proj.Status.slice(1);
                      const subLabel = proj.SubType ? SUB_TYPE_LABEL[proj.SubType] ?? proj.SubType : null;
                      return (
                        <TableRow key={proj.Id} className="hover:bg-muted/30 dark:hover:bg-muted/10 border-b border-border/50 transition-colors group">
                          <TableCell className="pl-5 py-3.5 cursor-pointer" onClick={() => navigate(`/projects/${proj.ProjectId}`)}>
                            <div className="flex items-center gap-3 min-w-0">
                              <div className="p-1.5 rounded-lg bg-violet-50 dark:bg-violet-900/20 shrink-0">
                                <FileText className="size-4 text-violet-500" />
                              </div>
                              <div className="min-w-0">
                                <p className="text-sm font-semibold truncate text-foreground group-hover:text-primary transition-colors">{proj.FileName}</p>
                                <p className="text-[11px] text-muted-foreground mt-0.5">
                                  {FILE_TYPE_LABEL[proj.FileType] ?? proj.FileType}{subLabel ? ` · ${subLabel}` : ""}
                                </p>
                              </div>
                            </div>
                          </TableCell>
                          <TableCell className="py-3.5">
                            <span className={`text-[11px] font-semibold px-2.5 py-1 rounded-full ${statusStyle}`}>{statusLabel}</span>
                          </TableCell>
                          <TableCell className="text-right py-3.5 text-sm font-medium tabular-nums">{proj.TotalRows.toLocaleString()}</TableCell>
                          <TableCell className="text-right py-3.5 tabular-nums">
                            <span className={`text-sm font-medium ${proj.PendingCount > 0 ? "text-amber-600" : "text-muted-foreground"}`}>
                              {proj.PendingCount.toLocaleString()}
                            </span>
                          </TableCell>
                          <TableCell className="text-right py-3.5 tabular-nums">
                            <span className={`text-sm font-medium ${proj.ApprovedCount > 0 ? "text-green-600" : "text-muted-foreground"}`}>
                              {proj.ApprovedCount.toLocaleString()}
                            </span>
                          </TableCell>
                          <TableCell className="text-right py-3.5 tabular-nums">
                            <span className={`text-sm font-medium ${proj.AppliedCount > 0 ? "text-blue-600" : "text-muted-foreground"}`}>
                              {proj.AppliedCount.toLocaleString()}
                            </span>
                          </TableCell>
                          <TableCell className="text-right py-3.5 tabular-nums">
                            <span className={`text-sm font-medium ${(proj.ArchivedCount ?? 0) > 0 ? "text-purple-600" : "text-muted-foreground"}`}>
                              {(proj.ArchivedCount ?? 0).toLocaleString()}
                            </span>
                          </TableCell>
                          <TableCell className="text-right py-3.5 text-sm text-muted-foreground whitespace-nowrap tabular-nums">
                            {new Date(proj.CreatedAt).toLocaleString("en-IN", {day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: true})}
                          </TableCell>
                          <TableCell className="text-right pr-4 py-3.5">
                            <div className="flex items-center justify-end gap-1">
                              <button
                                disabled={downloading === proj.ProjectId}
                                onClick={() => handleDownload(proj)}
                                title="Download project file"
                                className="p-1.5 rounded-lg hover:bg-blue-50 dark:hover:bg-blue-900/20 disabled:opacity-30 disabled:cursor-not-allowed text-muted-foreground hover:text-blue-600 transition-colors cursor-pointer"
                              >
                                {downloading === proj.ProjectId ? (
                                  <Loader2 className="size-4 animate-spin" />
                                ) : (
                                  <Download className="size-4" />
                                )}
                              </button>
                              {hasRole("admin") && (
                                <button
                                  disabled={deleting === proj.ProjectId}
                                  onClick={() => setConfirmProject(proj)}
                                  title={proj.TotalRows > 0 ? "Cannot delete — project has records" : "Delete project"}
                                  className="p-1.5 rounded-lg hover:bg-red-50 dark:hover:bg-red-900/20 disabled:opacity-30 disabled:cursor-not-allowed text-muted-foreground hover:text-red-600 transition-colors cursor-pointer"
                                >
                                  {deleting === proj.ProjectId ? (
                                    <Loader2 className="size-4 animate-spin" />
                                  ) : (
                                    <Trash2 className="size-4" />
                                  )}
                                </button>
                              )}
                            </div>
                          </TableCell>
                        </TableRow>
                      );
                    })
                  : (
                      <TableRow>
                        <TableCell colSpan={9} className="text-center py-20 text-muted-foreground">
                          <div className="flex flex-col items-center gap-3">
                            <div className="p-4 rounded-full bg-muted/50">
                              <FileText className="size-8 opacity-40" />
                            </div>
                            <div>
                              <p className="font-semibold text-foreground">No projects found</p>
                              <p className="text-sm mt-1">Try uploading a file or adjusting the filters.</p>
                            </div>
                          </div>
                        </TableCell>
                      </TableRow>
                    )
              }
            </TableBody>
          </Table>
        </div>

        {/* Pagination */}
        {!loading && total > PAGE_SIZE && (
          <div className="flex items-center justify-between gap-2 pt-1">
            <span className="text-sm text-muted-foreground">{total} total projects</span>
            <div className="flex items-center gap-2">
              <Button variant="outline" size="sm" disabled={page === 0}
                onClick={() => setPage((p) => Math.max(0, p - 1))}>Previous</Button>
              <span className="text-sm text-muted-foreground px-2">Page {page + 1} of {Math.ceil(total / PAGE_SIZE)}</span>
              <Button variant="outline" size="sm" disabled={projects.length < PAGE_SIZE}
                onClick={() => setPage((p) => p + 1)}>Next</Button>
            </div>
          </div>
        )}

      </div>
    </div>

      <Dialog open={!!confirmProject} onOpenChange={(open) => { if (!open) setConfirmProject(null); }}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <AlertTriangle className="size-5 text-red-500" />
              Delete project?
            </DialogTitle>
            <DialogDescription className="pt-1">
              <span className="font-medium text-foreground">{confirmProject?.FileName}</span>
              <br />
              This action cannot be undone. The project and its upload record will be permanently removed.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter className="gap-2 sm:gap-2">
            <Button variant="outline" onClick={() => setConfirmProject(null)}>Cancel</Button>
            <Button variant="destructive" onClick={handleDelete} disabled={!!deleting}>
              Delete
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}