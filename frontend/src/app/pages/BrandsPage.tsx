import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams, useParams } from "react-router";
import { Input } from "../components/ui/input";
import { Button } from "../components/ui/button";
import { Search, RefreshCw, LayoutGrid, List, Building2, FileText, ChevronUp, ChevronDown, ChevronsUpDown } from "lucide-react";
import { brandService } from "../services/brandService";
import { importService } from "../services/importService";
import { BrandResponse, FileType, ProjectResponse } from "../types";
import BrandCard from "../components/projects/BrandCard";
import { useUIStore } from "../store/uiStore";
import { useImportJobStore } from "../store/uiStore";
import { SUB_TYPE_LABEL, STATUS_STYLE, FILE_TYPES, FILE_TYPE_LABEL } from "../constants/records";

const PAGE_SIZE = 12;
type SortDir = "asc" | "desc";
type SortKey = "BrandName" | "Fruns" | "TotalRows" | "ExactMatches" | "NormalizedMatches" | "FuzzyMatches" | "AiResolved" | "NeedReview" | "NewRecords" | "ApprovedCount" | "RejectedCount" | "ImportCount";

function SortIcon({ col, sortBy, sortDir }: { col: SortKey; sortBy: SortKey; sortDir: SortDir }) {
  if (sortBy !== col) return <ChevronsUpDown className="size-3 ml-1 opacity-40" />;
  return sortDir === "asc" ? <ChevronUp className="size-3 ml-1" /> : <ChevronDown className="size-3 ml-1" />;
}

export default function BrandsPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { fileType: fileTypeParam } = useParams<{ fileType?: string }>();
  const { brandsView, setBrandsView } = useUIStore();

  const [fileType, setFileType] = useState<string>(fileTypeParam ?? searchParams.get("fileType") ?? FILE_TYPES.unit_address);

  // Sync fileType when URL param changes (user clicks a different sub-nav)
  useEffect(() => {
    if (fileTypeParam && fileTypeParam !== fileType) setFileType(fileTypeParam);
  }, [fileTypeParam]); // eslint-disable-line react-hooks/exhaustive-deps
  const isPartial = fileType === FILE_TYPES.partial_update;

  // ── Brand state ────────────────────────────────────────────────────────────
  const [brands, setBrands] = useState<BrandResponse[]>([]);
  const [brandTotal, setBrandTotal] = useState(0);
  const [brandPage, setBrandPage] = useState(0);
  const [brandSearch, setBrandSearch] = useState("");
  const [sortBy, setSortBy] = useState<SortKey>("BrandName");
  const [sortDir, setSortDir] = useState<SortDir>("asc");

  // ── Partial-update project state ───────────────────────────────────────────
  const [projects, setProjects] = useState<ProjectResponse[]>([]);
  const [projTotal, setProjTotal] = useState(0);
  const [projPage, setProjPage] = useState(0);
  const [projSearch, setProjSearch] = useState("");

  const [loading, setLoading] = useState(true);
  const searchTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const loadBrands = async (p: number, q: string, sb: SortKey, sd: SortDir, ft: string) => {
    setLoading(true);
    try {
      const data = await brandService.listBrands({
        skip: p * PAGE_SIZE, limit: PAGE_SIZE,
        search: q || undefined, sort_by: sb, sort_dir: sd,
        file_type: ft as FileType,
      });
      setBrands(data.Items ?? []);
      setBrandTotal(data.Total ?? 0);
    } catch { setBrands([]); setBrandTotal(0); }
    finally { setLoading(false); }
  };

  const loadProjects = async (p: number, q: string) => {
    setLoading(true);
    try {
      const data = await importService.listProjects(p * PAGE_SIZE, PAGE_SIZE, {
        file_type: FILE_TYPES.partial_update as FileType,
        search: q || undefined,
      });
      setProjects(data.Items ?? []);
      setProjTotal(data.Total ?? 0);
    } catch { setProjects([]); setProjTotal(0); }
    finally { setLoading(false); }
  };

  useEffect(() => {
    if (isPartial) loadProjects(projPage, projSearch.trim());
    else loadBrands(brandPage, brandSearch.trim(), sortBy, sortDir, fileType);
  }, [fileType, brandPage, sortBy, sortDir, projPage]); // eslint-disable-line react-hooks/exhaustive-deps

  const lastJobCompletedAt = useImportJobStore((s) => s.lastJobCompletedAt);
  useEffect(() => {
    if (!lastJobCompletedAt) return;
    if (isPartial) loadProjects(projPage, projSearch.trim());
    else loadBrands(brandPage, brandSearch.trim(), sortBy, sortDir, fileType);
  }, [lastJobCompletedAt]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleSearch = (value: string) => {
    if (searchTimer.current) clearTimeout(searchTimer.current);
    const trimmed = value.trim();
    if (isPartial) {
      setProjSearch(value);
      searchTimer.current = setTimeout(() => { setProjPage(0); loadProjects(0, trimmed); }, 300);
    } else {
      setBrandSearch(value);
      searchTimer.current = setTimeout(() => { setBrandPage(0); loadBrands(0, trimmed, sortBy, sortDir, fileType); }, 300);
    }
  };

  const handleSort = (col: SortKey) => {
    const newDir: SortDir = sortBy === col && sortDir === "asc" ? "desc" : "asc";
    setSortBy(col); setSortDir(newDir); setBrandPage(0);
  };

  const brandNavPath = (b: BrandResponse) =>
    b.FileType
      ? `/brands/${encodeURIComponent(b.BrandName)}?fileType=${b.FileType}`
      : `/brands/${encodeURIComponent(b.BrandName)}`;

  const ColHeader = ({ col, label, className = "" }: { col: SortKey; label: string; className?: string }) => (
    <button
      onClick={() => handleSort(col)}
      className={`flex items-center gap-0.5 uppercase tracking-wider text-[11px] font-semibold text-muted-foreground hover:text-foreground transition-colors ${className}`}
    >
      {label}<SortIcon col={col} sortBy={sortBy} sortDir={sortDir} />
    </button>
  );

  const skeletons = Array.from({ length: 8 });
  const total = isPartial ? projTotal : brandTotal;
  const currentSearch = isPartial ? projSearch : brandSearch;

  const getPageTitle = () => {
    if (fileType === FILE_TYPES.unit_address) return "Unit Address – Brands";
    if (fileType === FILE_TYPES.hq_address) return "HQ Address – Brands";
    if (fileType === FILE_TYPES.partial_update) return "Partial Updates";
    return "Brands";
  };

  return (
    <div className="p-4 lg:p-8">
      <div className="w-full mx-auto space-y-5">

        <div className="flex items-center gap-2">
          <div className="mr-auto">
            <h1 className="text-2xl lg:text-3xl font-bold text-foreground mb-0.5">{getPageTitle()}</h1>
            <p className="text-sm text-muted-foreground">
              {loading ? "Loading..." : isPartial
                ? `${total} project${total !== 1 ? "s" : ""}`
                : `${total} brand${total !== 1 ? "s" : ""}`}
            </p>
          </div>
          <div className="relative">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-4 text-muted-foreground" />
            <Input className="pl-9 w-52 h-9 text-sm"
              placeholder={isPartial ? "Search projects..." : "Search by brand / fruns..."}
              value={currentSearch} onChange={(e) => handleSearch(e.target.value)} />
          </div>
          <div className="flex items-center border border-border rounded-md overflow-hidden">
            <button onClick={() => setBrandsView("grid")}
              className={`p-2 transition-colors cursor-pointer ${brandsView === "grid" ? "bg-foreground text-white" : "bg-white text-muted-foreground hover:bg-muted/50"}`}>
              <LayoutGrid className="size-4" />
            </button>
            <button onClick={() => setBrandsView("list")}
              className={`p-2 transition-colors cursor-pointer ${brandsView === "list" ? "bg-foreground text-white" : "bg-white text-muted-foreground hover:bg-muted/50"}`}>
              <List className="size-4" />
            </button>
          </div>
          <Button variant="outline" size="sm"
            onClick={() => isPartial ? loadProjects(projPage, projSearch.trim()) : loadBrands(brandPage, brandSearch.trim(), sortBy, sortDir, fileType)}
            className="gap-1.5">
            <RefreshCw className="size-3.5" />
            Refresh
          </Button>
        </div>

        {/* ── Grid view ─────────────────────────────────────────────────────── */}
        {brandsView === "grid" ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
            {loading
              ? skeletons.map((_, i) => (
                <div key={i} className="bg-white border border-border rounded-xl p-5 space-y-4 animate-pulse">
                  <div className="flex items-center gap-3">
                    <div className="size-10 bg-muted rounded-lg" />
                    <div className="space-y-1.5 flex-1">
                      <div className="h-3.5 bg-muted rounded w-3/4" />
                      <div className="h-3 bg-muted rounded w-1/2" />
                    </div>
                  </div>
                  <div className="grid grid-cols-3 gap-2">
                    {[0, 1, 2].map((j) => <div key={j} className="h-12 bg-muted rounded-lg" />)}
                  </div>
                  <div className="h-3 bg-muted rounded w-full" />
                </div>
              ))
              : isPartial
                ? projects.length > 0
                  ? projects.map((proj) => {
                    const statusStyle = STATUS_STYLE[proj.Status] ?? "bg-slate-100 text-slate-500";
                    const statusLabel = proj.Status.charAt(0).toUpperCase() + proj.Status.slice(1);
                    const subLabel = proj.SubType ? SUB_TYPE_LABEL[proj.SubType] ?? proj.SubType : null;
                    const uploadDate = new Date(proj.CreatedAt).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: true, })
                    return (
                      <div
                        key={proj.Id}
                        onClick={() => navigate(`/projects/${proj.ProjectId}`)}
                        className="group relative bg-white border border-border rounded-xl p-5 cursor-pointer h-full
                                     hover:border-primary hover:shadow-md transition-all duration-150 flex flex-col gap-4"
                      >
                        <div className="flex items-start gap-3">
                          <div className="size-10 rounded-lg bg-violet-50 flex items-center justify-center shrink-0 group-hover:bg-violet-100 transition-colors">
                            <FileText className="size-5 text-violet-600" />
                          </div>
                          <div className="min-w-0 flex-1">
                            <p className="font-semibold text-foreground text-sm leading-snug truncate">{proj.FileName}</p>
                            <div className="flex items-center gap-1.5 mt-0.5 flex-wrap">
                              {subLabel && <p className="text-xs text-muted-foreground">{subLabel}</p>}
                              <span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded ${statusStyle}`}>{statusLabel}</span>
                            </div>
                          </div>
                        </div>
                        <div className="grid grid-cols-3 gap-2 text-center mt-auto">
                          <div className="bg-muted/50 rounded-lg py-2">
                            <p className="text-lg font-bold text-foreground">{proj.TotalRows.toLocaleString()}</p>
                            <p className="text-[10px] text-muted-foreground mt-0.5">Total</p>
                          </div>
                          <div className="bg-amber-50 rounded-lg py-2">
                            <p className="text-lg font-bold text-amber-700">{proj.PendingCount.toLocaleString()}</p>
                            <p className="text-[10px] text-amber-600 mt-0.5">Pending</p>
                          </div>
                          <div className="bg-green-50 rounded-lg py-2">
                            <p className="text-lg font-bold text-green-700">{proj.ApprovedCount.toLocaleString()}</p>
                            <p className="text-[10px] text-green-600 mt-0.5">Approved</p>
                          </div>
                        </div>
                        <div className="flex items-center justify-between text-xs text-muted-foreground border-t border-border pt-3">
                          <span>{FILE_TYPE_LABEL[proj.FileType] ?? proj.FileType}</span>
                          <span>{uploadDate}</span>
                        </div>
                      </div>
                    );
                  })
                  : (
                    <div className="col-span-full text-center py-20 text-muted-foreground">
                      <FileText className="size-10 mx-auto mb-3 opacity-40" />
                      <p className="font-medium">No partial update projects found</p>
                      <p className="text-sm mt-1">Upload a partial update file to see projects here.</p>
                    </div>
                  )
                : brands.length > 0
                  ? brands.map((b) => <BrandCard key={b.Id} brand={b} />)
                  : (
                    <div className="col-span-full text-center py-20 text-muted-foreground">
                      <Search className="size-10 mx-auto mb-3 opacity-40" />
                      <p className="font-medium">No brands found</p>
                      <p className="text-sm mt-1">Upload an import file to create brands automatically.</p>
                    </div>
                  )
            }
          </div>
        ) : (
          /* ── List view ──────────────────────────────────────────────────── */
          <div className="flex flex-col gap-1">
            {!loading && isPartial && projects.length > 0 && (
              <div className="grid grid-cols-[1fr_100px_80px_80px_80px_160px] gap-4 px-4 py-1.5 border-b border-border">
                <span className="uppercase tracking-wider text-[11px] font-semibold text-muted-foreground">File Name</span>
                <span className="uppercase tracking-wider text-[11px] font-semibold text-muted-foreground">Status</span>
                <span className="uppercase tracking-wider text-[11px] font-semibold text-muted-foreground text-right">Total</span>
                <span className="uppercase tracking-wider text-[11px] font-semibold text-muted-foreground text-right">Pending</span>
                <span className="uppercase tracking-wider text-[11px] font-semibold text-muted-foreground text-right">Approved</span>
                <span className="uppercase tracking-wider text-[11px] font-semibold text-muted-foreground text-right">Uploaded</span>
              </div>
            )}
            {!loading && !isPartial && brands.length > 0 && (
              <div className="grid grid-cols-[1fr_80px_100px_100px_100px_100px_80px] gap-4 px-4 py-1.5 border-b border-border">
                <ColHeader col="BrandName" label="Brand" />
                <ColHeader col="Fruns" label="Fruns" className="justify-end" />
                <ColHeader col="TotalRows" label="Total" className="justify-end" />
                <ColHeader col="ExactMatches" label="Matched" className="justify-end" />
                <ColHeader col="NeedReview" label="Review" className="justify-end" />
                <ColHeader col="ApprovedCount" label="Approved" className="justify-end" />
                <ColHeader col="ImportCount" label="Imports" className="justify-end" />
              </div>
            )}
            {loading
              ? skeletons.map((_, i) => (
                <div key={i} className="bg-white border border-border rounded-lg px-4 py-3 animate-pulse flex gap-4 items-center">
                  <div className="size-8 bg-muted rounded-lg shrink-0" />
                  <div className="h-3 bg-muted rounded w-48" />
                  <div className="ml-auto flex gap-6">
                    {[0, 1, 2, 3].map((j) => <div key={j} className="h-3 bg-muted rounded w-12" />)}
                  </div>
                </div>
              ))
              : isPartial
                ? projects.length > 0
                  ? projects.map((proj) => {
                    const statusStyle = STATUS_STYLE[proj.Status] ?? "bg-slate-100 text-slate-500";
                    const statusLabel = proj.Status.charAt(0).toUpperCase() + proj.Status.slice(1);
                    const subLabel = proj.SubType ? SUB_TYPE_LABEL[proj.SubType] ?? proj.SubType : "-";
                    return (
                      <div
                        key={proj.Id}
                        onClick={() => navigate(`/projects/${proj.ProjectId}`)}
                        className="group grid grid-cols-[1fr_100px_80px_80px_80px_160px] gap-4 items-center
                                     bg-white border border-border rounded-lg px-4 py-3 cursor-pointer
                                     hover:border-primary hover:shadow-sm transition-all duration-100"
                      >
                        <div className="flex items-center gap-3 min-w-0">
                          <div className="size-8 rounded-lg bg-violet-50 flex items-center justify-center shrink-0 group-hover:bg-violet-100 transition-colors">
                            <FileText className="size-4 text-violet-600" />
                          </div>
                          <div className="min-w-0">
                            <p className="font-semibold text-sm text-foreground truncate">{proj.FileName}</p>
                            <p className="text-[11px] text-muted-foreground truncate">{subLabel}</p>
                          </div>
                        </div>
                        <span className={`text-[11px] font-semibold px-2 py-0.5 rounded w-fit ${statusStyle}`}>{statusLabel}</span>
                        <span className="text-sm text-right font-medium">{proj.TotalRows.toLocaleString()}</span>
                        <span className={`text-sm text-right font-medium ${proj.PendingCount > 0 ? "text-amber-600" : "text-muted-foreground"}`}>{proj.PendingCount.toLocaleString()}</span>
                        <span className="text-sm text-right text-green-700 font-medium">{proj.ApprovedCount.toLocaleString()}</span>
                        <span className="text-xs text-right text-muted-foreground whitespace-nowrap">
                          {new Date(proj.CreatedAt).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: true })}
                        </span>
                      </div>
                    );
                  })
                  : (
                    <div className="text-center py-20 text-muted-foreground">
                      <FileText className="size-10 mx-auto mb-3 opacity-40" />
                      <p className="font-medium">No partial update projects found</p>
                    </div>
                  )
                : brands.length > 0
                  ? brands.map((b) => {
                    const autoProcessed = b.ExactMatches + b.NormalizedMatches + b.AiResolved + b.FuzzyMatches;
                    return (
                      <div
                        key={b.Id}
                        onClick={() => navigate(brandNavPath(b))}
                        className="group grid grid-cols-[1fr_80px_100px_100px_100px_100px_80px] gap-4 items-center
                                     bg-white border border-border rounded-lg px-4 py-3 cursor-pointer
                                     hover:border-primary hover:shadow-sm transition-all duration-100"
                      >
                        <div className="flex items-center gap-3 min-w-0">
                          <div className="size-8 rounded-lg bg-blue-50 flex items-center justify-center shrink-0 group-hover:bg-blue-100 transition-colors">
                            <Building2 className="size-4 text-blue-600" />
                          </div>
                          <div className="min-w-0">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <p className="font-semibold text-sm text-foreground truncate">{b.BrandName}</p>
                            </div>
                            {b.FileType && <p className="text-[11px] text-muted-foreground truncate">{FILE_TYPE_LABEL[b.FileType] ?? b.FileType}</p>}
                          </div>
                        </div>
                        <span className="text-sm text-right text-foreground font-medium">{b.Fruns ?? ""}</span>
                        <span className="text-sm text-right text-foreground font-medium">{b.TotalRows.toLocaleString()}</span>
                        <span className="text-sm text-right text-green-700 font-medium">{autoProcessed.toLocaleString()}</span>
                        <span className="text-sm text-right text-amber-700 font-medium">{b.NeedReview.toLocaleString()}</span>
                        <span className="text-sm text-right text-blue-700 font-medium">{b.ApprovedCount.toLocaleString()}</span>
                        <span className="text-sm text-right text-muted-foreground">{b.ImportCount}</span>
                      </div>
                    );
                  })
                  : (
                    <div className="text-center py-20 text-muted-foreground">
                      <Search className="size-10 mx-auto mb-3 opacity-40" />
                      <p className="font-medium">No brands found</p>
                    </div>
                  )
            }
          </div>
        )}

        {/* ── Pagination ───────────────────────────────────────────────────── */}
        {!loading && isPartial && projTotal > PAGE_SIZE && (
          <div className="flex items-center justify-end gap-2 pt-2">
            <Button variant="outline" size="sm" disabled={projPage === 0}
              onClick={() => setProjPage((p) => Math.max(0, p - 1))}>Previous</Button>
            <span className="text-sm text-muted-foreground px-1">Page {projPage + 1} of {Math.ceil(projTotal / PAGE_SIZE)}</span>
            <Button variant="outline" size="sm" disabled={projects.length < PAGE_SIZE}
              onClick={() => setProjPage((p) => p + 1)}>Next</Button>
          </div>
        )}
        {!loading && !isPartial && brandTotal > PAGE_SIZE && (
          <div className="flex items-center justify-end gap-2 pt-2">
            <Button variant="outline" size="sm" disabled={brandPage === 0}
              onClick={() => setBrandPage((p) => Math.max(0, p - 1))}>Previous</Button>
            <span className="text-sm text-muted-foreground px-1">Page {brandPage + 1} of {Math.ceil(brandTotal / PAGE_SIZE)}</span>
            <Button variant="outline" size="sm" disabled={brands.length < PAGE_SIZE}
              onClick={() => setBrandPage((p) => p + 1)}>Next</Button>
          </div>
        )}

      </div>
    </div>
  );
}