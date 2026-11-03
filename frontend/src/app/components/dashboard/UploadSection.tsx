import { useRef, useState } from "react";
import * as XLSX from "xlsx";
import {
  Upload, AlertCircle, MapPin, Building2, Users, CheckCircle2, FileSpreadsheet, Loader2, Phone, Check, X, Download,
} from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "../ui/card";
import { Button } from "../ui/button";
import { Switch } from "../ui/switch";
import { cn } from "../ui/utils";
import { PARTIAL_UPDATE_INFO } from "./partialUpdateInfo";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "../ui/select";
import { importService } from "../../services/importService";
import { AnalyzeResponse, FileType, PartialUpdateSubType } from "../../types";
import { toast } from "sonner";

const IMPORT_TYPE_OPTIONS = [
  { value: "unit_address",    label: "Unit Address List",    desc: "Unit-level franchisee address data",   icon: MapPin },
  { value: "hq_address",      label: "Headquarters Address", desc: "Franchisee HQ location data",          icon: Building2 },
  { value: "partial_update", label: "Partial Update",       desc: "Phone, email or contact field updates", icon: Users },
];

interface UploadSectionProps {
  onUploaded: (projectId: string, taskId: string | undefined, fileName: string) => void;
}

type ApiValidationDetail = {
  message?: string;
  errors?: string[];
  warnings?: string[];
};

const formatValidationDetail = (detail: unknown, fallback: string): string => {
  if (typeof detail === "string" && detail.trim()) return detail;
  if (!detail || typeof detail !== "object") return fallback;

  const typed = detail as ApiValidationDetail;
  if (Array.isArray(typed.errors) && typed.errors.length) {
    const missingErrors = typed.errors.filter((msg) => /missing required column/i.test(msg));
    if (missingErrors.length) return missingErrors.join(" | ");
    return typed.errors[0];
  }
  if (typed.message?.trim()) return typed.message.trim();
  return fallback;
};

const formatFileSize = (bytes: number): string =>
  bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`;

function SectionLabel({ step, children }: { step: number; children: React.ReactNode }) {
  return (
    <div className="mb-3 flex items-center gap-2.5">
      <span className="flex size-5 items-center justify-center rounded-full bg-primary text-[11px] font-semibold text-primary-foreground">
        {step}
      </span>
      <h5 className="text-sm font-medium text-foreground">{children}</h5>
    </div>
  );
}

export default function UploadSection({ onUploaded }: UploadSectionProps) {
  const [dragActive, setDragActive]           = useState(false);
  const [reading, setReading]                 = useState(false);
  const [analyzing, setAnalyzing]             = useState(false);
  const [processing, setProcessing]           = useState(false);
  const [sheetNames, setSheetNames]           = useState<string[]>([]);
  const [selectedSheet, setSelectedSheet]     = useState<string | null>(null);
  const [previewFile, setPreviewFile]         = useState<File | null>(null);
  const [analyzeResult, setAnalyzeResult]     = useState<AnalyzeResponse | null>(null);
  const [selectedImportType, setSelectedImportType] = useState<FileType>("unit_address");
  const [selectedSubType, setSelectedSubType]         = useState<PartialUpdateSubType>("phone_by_address");
  const [validationError, setValidationError]         = useState("");
  const [groupByHqPhone, setGroupByHqPhone]           = useState(false);
  const [downloadingTemplate, setDownloadingTemplate] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const validateFile = (file: File) => {
    const ext = file.name.substring(file.name.lastIndexOf(".")).toLowerCase();
    if (![".xlsx"].includes(ext)) {
      setValidationError("Invalid file type. Allowed: .xlsx");
      return false;
    }
    setValidationError("");
    return true;
  };

  const handlePreviewFile = (file: File) => {
    if (!validateFile(file)) return;
    setAnalyzeResult(null);
    setReading(true);
    const reader = new FileReader();
    reader.onload = (ev) => {
      try {
        const data = new Uint8Array(ev.target?.result as ArrayBuffer);
        const wb = XLSX.read(data, { type: "array" });
        setSheetNames(wb.SheetNames ?? []);
        setSelectedSheet(wb.SheetNames?.[0] ?? null);
        setPreviewFile(file);
      } catch {
        setSheetNames([]);
        setSelectedSheet(null);
        setPreviewFile(null);
      } finally {
        setReading(false);
      }
    };
    reader.onerror = () => setReading(false);
    reader.readAsArrayBuffer(file);
  };

  const analyzeFile = async (file: File, sheetName?: string) => {
    if (!validateFile(file)) return;
    setAnalyzing(true);
    try {
      const subType = selectedImportType === "partial_update" ? selectedSubType : undefined;
      const result = await importService.analyze(
        file, selectedImportType, sheetName, subType,
        selectedImportType === "unit_address" ? groupByHqPhone : undefined,
      );
      setAnalyzeResult(result);
      toast.success("File validated successfully");
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      const msg = formatValidationDetail(detail, "File validation failed. Please try again.");
      setValidationError(msg);
    } finally {
      setAnalyzing(false);
    }
  };

  const confirmAndProcess = async () => {
    if (!analyzeResult) return;
    setProcessing(true);
    try {
      const result = await importService.process(analyzeResult.ProjectId, analyzeResult.SheetName);
      setPreviewFile(null);
      setSheetNames([]);
      setSelectedSheet(null);
      setAnalyzeResult(null);
      toast.success("Import started successfully");
      onUploaded(result.ProjectId, result.TaskId, analyzeResult.FileName);
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      const msg = formatValidationDetail(detail, "Failed to start import. Please try again.");
      setValidationError(msg);
    } finally {
      setProcessing(false);
    }
  };

  const downloadTemplate = async () => {
    setDownloadingTemplate(true);
    try {
      const { blob, filename } = await importService.downloadTemplate(
        selectedImportType, selectedImportType === "partial_update" ? selectedSubType : undefined,
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
    } catch {
      toast.error("Could not download the template. Please try again.");
    } finally {
      setDownloadingTemplate(false);
    }
  };

  const resetUpload = () => {
    setPreviewFile(null);
    setSheetNames([]);
    setSelectedSheet(null);
    setAnalyzeResult(null);
    setValidationError("");
  };

  const handleDrag = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(e.type === "dragenter" || e.type === "dragover");
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setDragActive(false);
    const file = e.dataTransfer.files[0];
    if (file) handlePreviewFile(file);
  };

  const busy = reading || analyzing;
  const locked = !!analyzeResult || analyzing;
  const showHqOption = selectedImportType === "unit_address" && !analyzeResult;
  const showSubType = selectedImportType === "partial_update" && !analyzeResult;
  const fileStep = showHqOption || showSubType ? 3 : 2;
  const subTypeInfo = PARTIAL_UPDATE_INFO[selectedSubType];
  const templateButton = (
    <Button
      variant="outline"
      size="sm"
      className="shrink-0 gap-1.5 bg-card"
      onClick={downloadTemplate}
      disabled={busy || downloadingTemplate}
    >
      {downloadingTemplate ? <Loader2 className="size-3.5 animate-spin" /> : <Download className="size-3.5" />}
      Download template
    </Button>
  );

  return (
    <Card className="border-border shadow-sm">
      <CardHeader className="border-b">
        <CardTitle className="text-base font-semibold">Upload New Data</CardTitle>
        <CardDescription className="text-sm">
          Choose what you are importing, set any options, then add your Excel file.
        </CardDescription>
      </CardHeader>

      <CardContent className="space-y-7 pt-6">
        {/* Step 1: import type */}
        <section>
          <SectionLabel step={1}>Import type</SectionLabel>
          <div role="radiogroup" aria-label="Import type" className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            {IMPORT_TYPE_OPTIONS.map((opt) => {
              const Icon = opt.icon;
              const selected = selectedImportType === opt.value;
              return (
                <button
                  key={opt.value}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  disabled={locked}
                  onClick={() => setSelectedImportType(opt.value as FileType)}
                  className={cn(
                    "flex items-center gap-3 rounded-xl border p-4 text-left transition-all outline-none",
                    "focus-visible:ring-[3px] focus-visible:ring-ring/40 disabled:cursor-not-allowed",
                    selected
                      ? "border-primary bg-accent ring-1 ring-primary"
                      : "border-border bg-card hover:border-primary/40 hover:bg-accent/50",
                    locked && !selected && "opacity-50",
                  )}
                >
                  <span
                    className={cn(
                      "flex size-10 shrink-0 items-center justify-center rounded-lg",
                      selected ? "bg-primary text-primary-foreground" : "bg-accent text-primary",
                    )}
                  >
                    <Icon className="size-5" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block text-sm font-medium text-foreground">{opt.label}</span>
                    <span className="mt-0.5 block text-xs text-muted-foreground">{opt.desc}</span>
                  </span>
                  <span
                    aria-hidden
                    className={cn(
                      "flex size-5 shrink-0 items-center justify-center rounded-full border transition-colors",
                      selected ? "border-primary bg-primary text-primary-foreground" : "border-border bg-card",
                    )}
                  >
                    {selected && <Check className="size-3" strokeWidth={3} />}
                  </span>
                </button>
              );
            })}
          </div>
        </section>

        {/* Step 2 (partial update): operation type */}
        {showSubType && (
          <section>
            <SectionLabel step={2}>Operation</SectionLabel>
            <Select
              value={selectedSubType}
              onValueChange={(v) => setSelectedSubType(v as PartialUpdateSubType)}
              disabled={analyzing}
            >
              <SelectTrigger className="h-10 w-full border-slate-300 text-sm">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="phone_by_address">Update Unit Phone — match by address</SelectItem>
                <SelectItem value="phone_by_unit_id">Update Unit Phone — by Unit ID (auto-approve)</SelectItem>
                <SelectItem value="units_for_franchisee">New / Existing Units for Franchisee</SelectItem>
                <SelectItem value="contact_social">Update Contact Social / Email fields</SelectItem>
                <SelectItem value="contact_by_id">Update Contact — by Contact ID (auto-approve)</SelectItem>
                <SelectItem value="contacts_for_franchisee">Add Contacts to Franchisee (by Franchisee ID)</SelectItem>
                <SelectItem value="contacts_by_company">Add Contacts — match by Company Name</SelectItem>
              </SelectContent>
            </Select>

            <div className="mt-3 overflow-hidden rounded-xl border border-primary/40 bg-accent/60">
              <dl className="space-y-3 p-4 text-xs">
                <div className="grid gap-1 sm:grid-cols-[7rem_1fr] sm:gap-3">
                  <dt className="font-medium text-foreground">Matched by</dt>
                  <dd className="text-muted-foreground">{subTypeInfo.matchedBy}</dd>
                </div>
                <div className="grid gap-1 sm:grid-cols-[7rem_1fr] sm:gap-3">
                  <dt className="font-medium text-foreground">Updates</dt>
                  <dd className="text-muted-foreground">{subTypeInfo.updates}</dd>
                </div>
                <div className="grid gap-1 sm:grid-cols-[7rem_1fr] sm:gap-3">
                  <dt className="font-medium text-foreground">Otherwise</dt>
                  <dd className="text-muted-foreground">{subTypeInfo.otherwise}</dd>
                </div>
                <div className="grid gap-1 sm:grid-cols-[7rem_1fr] sm:gap-3">
                  <dt className="font-medium text-foreground">Review</dt>
                  <dd>
                    <span
                      className={cn(
                        "rounded-full border px-2 py-0.5 font-medium",
                        subTypeInfo.autoApproved
                          ? "border-primary/20 bg-card text-primary"
                          : "border-amber-200 bg-amber-50 text-amber-800",
                      )}
                    >
                      {subTypeInfo.autoApproved ? "Matched rows are auto-approved" : "Every row is reviewed"}
                    </span>
                  </dd>
                </div>
              </dl>
              <div className="flex items-center justify-between gap-3 border-t border-primary/15 px-4 py-2.5">
                <p className="text-xs text-muted-foreground">
                  Empty Excel file with every accepted column. Required columns are highlighted in blue.
                </p>
                {templateButton}
              </div>
            </div>
          </section>
        )}

        {/* Step 2 (unit address): matching options */}
        {showHqOption && (
          <section>
            <SectionLabel step={2}>Matching options</SectionLabel>
            <div
              className={cn(
                "overflow-hidden rounded-xl border transition-colors",
                groupByHqPhone ? "border-primary/40 bg-accent/60" : "border-border bg-card",
              )}
            >
              <label
                htmlFor="group-by-hq-phone"
                className={cn("flex items-center gap-4 p-4", analyzing ? "cursor-not-allowed" : "cursor-pointer")}
              >
                <span
                  className={cn(
                    "flex size-10 shrink-0 items-center justify-center rounded-lg",
                    groupByHqPhone ? "bg-primary text-primary-foreground" : "bg-accent text-primary",
                  )}
                >
                  <Phone className="size-5" />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block text-sm font-medium text-foreground">Group records by HQ Phone</span>
                  <span className="mt-0.5 block text-xs text-muted-foreground">
                    Rows that share an HQ Phone 1 are treated as one franchisee.
                  </span>
                </span>
                <span className="flex shrink-0 items-center gap-2.5">
                  <span
                    className={cn(
                      "text-xs font-medium",
                      groupByHqPhone ? "text-primary" : "text-muted-foreground",
                    )}
                  >
                    {groupByHqPhone ? "On" : "Off"}
                  </span>
                  <Switch
                    id="group-by-hq-phone"
                    checked={groupByHqPhone}
                    onCheckedChange={setGroupByHqPhone}
                    disabled={analyzing}
                  />
                </span>
              </label>

              {groupByHqPhone && (
                <ul className="space-y-1.5 border-t border-primary/15 px-4 py-3 text-xs text-muted-foreground">
                  <li className="flex items-start gap-2">
                    <Check className="mt-0.5 size-3.5 shrink-0 text-primary" />
                    HQ Phone 1 becomes an additional franchisee match signal.
                  </li>
                  <li className="flex items-start gap-2">
                    <Check className="mt-0.5 size-3.5 shrink-0 text-primary" />
                    Within a brand, the first row of each group decides the franchisee for the whole group.
                  </li>
                  <li className="flex items-start gap-2">
                    <Check className="mt-0.5 size-3.5 shrink-0 text-primary" />
                    Rows that matched a different franchisee on their own are flagged for review.
                  </li>
                </ul>
              )}
            </div>
          </section>
        )}

        {/* Step: file */}
        {!analyzeResult && (
          <section>
            <SectionLabel step={fileStep}>Excel file</SectionLabel>
            <input
              ref={fileInputRef}
              type="file"
              accept=".xlsx"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) handlePreviewFile(f);
                e.target.value = "";
              }}
            />

            {(!previewFile || busy) && (
              <div
                role="button"
                tabIndex={busy ? -1 : 0}
                aria-label="Upload Excel file"
                className={cn(
                  "flex min-h-52 flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-10 text-center outline-none transition-colors",
                  "focus-visible:ring-[3px] focus-visible:ring-ring/40",
                  dragActive ? "border-primary bg-accent" : "border-border bg-accent/30",
                  busy ? "cursor-default" : "cursor-pointer hover:border-primary/60 hover:bg-accent/60",
                )}
                onDragEnter={handleDrag}
                onDragLeave={handleDrag}
                onDragOver={handleDrag}
                onDrop={handleDrop}
                onClick={() => !busy && fileInputRef.current?.click()}
                onKeyDown={(e) => {
                  if (!busy && (e.key === "Enter" || e.key === " ")) {
                    e.preventDefault();
                    fileInputRef.current?.click();
                  }
                }}
              >
                {busy ? (
                  <>
                    <span className="flex size-14 items-center justify-center rounded-full bg-primary/10">
                      <Loader2 className="size-7 animate-spin text-primary" />
                    </span>
                    <p className="mt-4 text-sm font-semibold text-foreground">
                      {reading ? "Reading file…" : "Validating file…"}
                    </p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {reading ? "Parsing spreadsheet data" : "Checking columns and data format"}
                    </p>
                  </>
                ) : (
                  <>
                    <span className="flex size-14 items-center justify-center rounded-full bg-primary/10">
                      <Upload className="size-7 text-primary" />
                    </span>
                    <p className="mt-4 text-sm font-semibold text-foreground">
                      {dragActive ? "Drop to upload" : "Drag and drop your Excel file here"}
                    </p>
                    <p className="mt-1 text-xs text-muted-foreground">or</p>
                    <Button
                      variant="outline"
                      size="sm"
                      className="mt-2"
                      onClick={(e) => { e.stopPropagation(); fileInputRef.current?.click(); }}
                    >
                      Browse files
                    </Button>
                    <p className="mt-4 text-xs text-muted-foreground">Supported format: .xlsx</p>
                  </>
                )}
              </div>
            )}

            {previewFile && !busy && (
              <div className="rounded-xl border border-border bg-card">
                <div className="flex items-center gap-3 p-4">
                  <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-accent text-primary">
                    <FileSpreadsheet className="size-5" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium text-foreground">{previewFile.name}</p>
                    <p className="text-xs text-muted-foreground">{formatFileSize(previewFile.size)}</p>
                  </div>
                  <Button
                    variant="ghost"
                    size="icon"
                    className="size-8 text-muted-foreground"
                    onClick={resetUpload}
                    aria-label="Remove file"
                  >
                    <X className="size-4" />
                  </Button>
                </div>

                <div className="flex flex-wrap items-end justify-between gap-3 border-t bg-accent/30 px-4 py-3">
                  {sheetNames.length > 0 ? (
                    <div className="space-y-1.5">
                      <p className="text-xs font-medium text-muted-foreground">Sheet</p>
                      <Select value={selectedSheet ?? ""} onValueChange={(v) => setSelectedSheet(v || null)}>
                        <SelectTrigger className="h-9 w-64 border-slate-300 bg-card shadow-xs"><SelectValue /></SelectTrigger>
                        <SelectContent>
                          {sheetNames.map((s) => <SelectItem key={s} value={s}>{s}</SelectItem>)}
                        </SelectContent>
                      </Select>
                    </div>
                  ) : <span />}
                  <div className="flex gap-2">
                    <Button variant="outline" onClick={resetUpload}>Cancel</Button>
                    <Button
                      onClick={() =>
                        sheetNames.length > 0
                          ? analyzeFile(previewFile, selectedSheet ?? undefined)
                          : analyzeFile(previewFile)
                      }
                      disabled={(sheetNames.length > 0 && !selectedSheet) || analyzing}
                    >
                      {sheetNames.length > 0 ? "Validate sheet" : "Validate file"}
                    </Button>
                  </div>
                </div>
              </div>
            )}
          </section>
        )}

        {/* Analyze result: ready to import */}
        {analyzeResult && (
          <section className="rounded-xl border border-primary/30 bg-accent/60">
            <div className="flex items-start gap-3 p-5">
              <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground">
                <CheckCircle2 className="size-5" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-semibold text-foreground">{analyzeResult.FileName}</p>
                <p className="mt-0.5 text-xs text-muted-foreground">Columns validated. Ready to import.</p>
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  <span className="rounded-full border border-primary/20 bg-card px-2.5 py-0.5 text-xs font-medium text-primary">
                    {IMPORT_TYPE_OPTIONS.find((o) => o.value === selectedImportType)?.label}
                  </span>
                  {selectedImportType === "unit_address" && groupByHqPhone && (
                    <span className="rounded-full border border-primary/20 bg-card px-2.5 py-0.5 text-xs font-medium text-primary">
                      Grouped by HQ Phone
                    </span>
                  )}
                </div>
              </div>
            </div>

            {analyzeResult.Warnings && analyzeResult.Warnings.length > 0 && (
              <ul className="mx-5 mb-4 space-y-1 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-800">
                {analyzeResult.Warnings.map((w, i) => (
                  <li key={i} className="flex items-start gap-1.5">
                    <AlertCircle className="mt-0.5 size-3.5 shrink-0" />{w}
                  </li>
                ))}
              </ul>
            )}

            <div className="flex justify-end gap-2 border-t border-primary/15 px-5 py-3">
              <Button variant="outline" onClick={resetUpload} disabled={processing}>
                Cancel
              </Button>
              <Button onClick={confirmAndProcess} disabled={processing} className="gap-2">
                {processing ? (
                  <><Loader2 className="size-4 animate-spin" /> Starting…</>
                ) : (
                  <><CheckCircle2 className="size-4" /> Confirm &amp; Import</>
                )}
              </Button>
            </div>
          </section>
        )}

        {validationError && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2.5 text-sm text-destructive"
          >
            <AlertCircle className="mt-0.5 size-4 shrink-0" />
            <span>{validationError}</span>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
