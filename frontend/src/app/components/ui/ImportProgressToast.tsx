/**
 * ImportProgressToast
 * ─────────────────────
 * Floating top-right panel that shows ALL active import/apply jobs simultaneously.
 * - On mount: calls /imports/tasks/active to re-hydrate after a page refresh.
 * - Polls each job with exponential backoff (2 s → up to 15 s) while PENDING/STARTED/PROGRESS.
 * - Each job card auto-dismisses 6 s after SUCCESS/FAILURE.
 * - The whole panel is draggable.
 */
import { useEffect, useRef, useState } from "react";
import { CheckCircle2, AlertCircle, X, Loader2, FileUp, Database, Trash } from "lucide-react";
import { importService } from "../../services/importService";
import { ImportJob, useImportJobStore } from "../../store/uiStore";
import { Progress } from "./progress";

const STAGE_LABEL: Record<string, string> = {
  parsing_file:        "Parsing spreadsheet…",
  loading_candidates:  "Loading DB candidates…",
  indexing_candidates: "Building match index…",
  building_index:      "Building match index…",
  matching_records:    "Matching records…",
  saving_records:      "Saving match results…",
  applying_records:    "Applying to DB…",
  processing:          "Processing…",
};

function getStageLabel(stage?: string): string {
  if (!stage) return "Processing…";
  const normalized = stage.toLowerCase();
  if (STAGE_LABEL[normalized] !== undefined) {
    return STAGE_LABEL[normalized];
  }
  if (normalized.startsWith("matching_")) {
    const brand = normalized.replace("matching_", "").replace(/_/g, " ");
    const formattedBrand = brand.split(" ").map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
    return `Matching ${formattedBrand}…`;
  }
  // Fallback to capitalizing the stage
  return stage.split("_").map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");
}

const POLL_INITIAL_MS  = 2_000;   // first interval
const POLL_MAX_MS      = 15_000;  // cap
const POLL_MULTIPLIER  = 1.5;     // growth factor per step
const DISMISS_AFTER_MS = 6_000;

// ── Per-job card ──────────────────────────────────────────────────────────────
function JobCard({ job, onDismiss }: { job: ImportJob; onDismiss: () => void }) {
  const isApply   = job.taskType === "apply" || job.taskType === "apply_brand" || job.taskType === "apply_project";
  const isDelete  = job.taskType === "delete" || job.taskType === "delete_project";
  const isActive  = job.status === "processing";
  const isSuccess = job.status === "success";
  const isFailed  = job.status === "failed";
  const percent   = job.progress?.percent ?? (isSuccess ? 100 : 0);
  const subtitle  = isApply && job.brandName ? job.brandName : job.fileName;
  const isDeleteStage = isDelete || (!!job.progress?.stage && job.progress.stage.toLowerCase().includes("delete"));

  const titleActive  = isDelete ? "Deleting project…" : isApply ? "Applying to DB…"  : "Processing file…";
  const titleSuccess = isDelete ? "Delete complete"  : isApply ? "Apply complete"   : "Import complete";
  const titleFailed  = isDelete ? "Delete failed"    : isApply ? "Apply failed"     : "Import failed";

  return (
    <div
      className={`
        w-80 rounded-xl border shadow-xl bg-white
        ${isFailed  ? "border-red-200"
          : isSuccess ? "border-green-200"
          : "border-border"}
        transition-shadow duration-300
      `}
    >
      <div className="p-4">
        <div className="flex items-start gap-3">
          <div className={`mt-0.5 shrink-0 ${isFailed ? "text-red-500" : isSuccess ? "text-green-500" : "text-blue-500"}`}>
            {isActive  && <Loader2 className="size-5 animate-spin" />}
            {isSuccess && <CheckCircle2 className="size-5" />}
            {isFailed  && <AlertCircle className="size-5" />}
          </div>
          <div className="flex-1 min-w-0">
            <div className="flex items-center justify-between gap-2">
              <p className="text-sm font-semibold text-foreground truncate">
                {isActive ? titleActive : isSuccess ? titleSuccess : titleFailed}
              </p>
              {(isSuccess || isFailed) && (
                <button onClick={onDismiss} className="text-muted-foreground hover:text-foreground shrink-0">
                  <X className="size-4" />
                </button>
              )}
            </div>
            <p className="text-xs text-muted-foreground truncate mt-0.5">
              {isDelete
                ? <><Trash className="size-3 inline mr-1 text-red-500" />{subtitle}</>
                : isApply
                ? <><Database className="size-3 inline mr-1" />{subtitle}</>
                : <><FileUp className="size-3 inline mr-1" />{subtitle}</>}
            </p>
          </div>
        </div>

        {!isFailed && (
          <div className="mt-3 space-y-1">
            {!isDeleteStage && (
              <Progress value={percent} className={`h-1.5 ${isSuccess ? "[&>div]:bg-green-500" : ""}`} />
            )}
            <div className="flex items-center justify-between text-xs text-muted-foreground gap-2">
              {isActive && job.progress ? (
                <>
                  <span className="italic truncate max-w-[130px]" title={getStageLabel(job.progress.stage)}>
                    {getStageLabel(job.progress.stage)}
                  </span>
                  <span className="shrink-0 font-medium">
                    {job.progress.total > 0 ? (
                      `${job.progress.current.toLocaleString()} / ${job.progress.total.toLocaleString()} ${isApply ? "records" : "rows"} (${percent}%)`
                    ) : (
                      "Starting…"
                    )}
                  </span>
                </>
              ) : isSuccess ? (
                <span className="text-green-600 font-medium">
                  {isDelete ? "Project deleted successfully" : isApply ? "All records applied" : "All rows processed"}
                </span>
              ) : (
                <span>Starting…</span>
              )}
            </div>
          </div>
        )}

        {isFailed && job.error && (
          <p className="mt-2 text-xs text-red-600">{job.error}</p>
        )}

        {isSuccess && isApply && job.result && (
          <div className="mt-3 grid grid-cols-3 gap-1 text-center">
            <div className="rounded-md bg-green-50 border border-green-100 px-1 py-1.5">
              <p className="text-sm font-bold text-green-700">{job.result.inserted.toLocaleString()}</p>
              <p className="text-[10px] text-green-600 mt-0.5">Inserted</p>
            </div>
            <div className="rounded-md bg-blue-50 border border-blue-100 px-1 py-1.5">
              <p className="text-sm font-bold text-blue-700">{job.result.updated.toLocaleString()}</p>
              <p className="text-[10px] text-blue-600 mt-0.5">Updated</p>
            </div>
            <div className="rounded-md bg-red-50 border border-red-100 px-1 py-1.5">
              <p className="text-sm font-bold text-red-700">{(job.result.rejected + job.result.errors).toLocaleString()}</p>
              <p className="text-[10px] text-red-600 mt-0.5">Rejected</p>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

// ── Main component ────────────────────────────────────────────────────────────
export default function ImportProgressToast() {
  const { importJobs, setImportJob, removeImportJob, updateImportJob, notifyJobCompleted } = useImportJobStore();

  const pollsRef     = useRef<Map<string, ReturnType<typeof setInterval>>>(new Map());
  const dismissesRef = useRef<Map<string, ReturnType<typeof setTimeout>>>(new Map());

  // ── Drag state ─────────────────────────────────────────────────────────
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null);
  const dragOrigin    = useRef<{ mx: number; my: number; px: number; py: number } | null>(null);
  const panelRef      = useRef<HTMLDivElement>(null);

  const clamp = (x: number, y: number) => {
    const panelW = panelRef.current?.offsetWidth  ?? 320;
    const panelH = panelRef.current?.offsetHeight ?? 120;
    const maxX = window.innerWidth  - panelW  - 8;
    const maxY = window.innerHeight - panelH  - 8;
    return {
      x: Math.max(8, Math.min(x, maxX)),
      y: Math.max(8, Math.min(y, maxY)),
    };
  };

  const handleMouseDown = (e: React.MouseEvent) => {
    if ((e.target as HTMLElement).closest("button")) return;
    const cur = pos ?? { x: window.innerWidth - 336, y: 16 };
    dragOrigin.current = { mx: e.clientX, my: e.clientY, px: cur.x, py: cur.y };
    e.preventDefault();
  };

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!dragOrigin.current) return;
      const { mx, my, px, py } = dragOrigin.current;
      setPos(clamp(px + e.clientX - mx, py + e.clientY - my));
    };
    const onUp = () => { dragOrigin.current = null; };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => { window.removeEventListener("mousemove", onMove); window.removeEventListener("mouseup", onUp); };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Keep panel inside viewport on window resize
  useEffect(() => {
    const handleResize = () => {
      setPos((prev) => {
        if (!prev) return null;
        return clamp(prev.x, prev.y);
      });
    };
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ── Re-hydrate ALL active tasks on mount ───────────────────────────────
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const tasks = await importService.getActiveTasks();
        for (const t of tasks) {
          if (cancelled) return;
          if (useImportJobStore.getState().importJobs.some((j) => j.taskId === t.Id)) continue;

          const live = await importService.getTaskStatus(t.Id);
          if (cancelled) return;
          const upper = live.Status?.toUpperCase();

          if (upper === "SUCCESS") {
            setImportJob({
              taskId: t.Id, projectId: t.ProjectId ?? "", fileName: t.FileName ?? t.BrandName ?? "File",
              taskType: t.TaskType, brandName: t.BrandName, status: "success",
              progress: { current: t.ProgressTotal, total: t.ProgressTotal, percent: 100 },
            });
          } else if (upper === "FAILURE") {
            setImportJob({
              taskId: t.Id, projectId: t.ProjectId ?? "", fileName: t.FileName ?? t.BrandName ?? "File",
              taskType: t.TaskType, brandName: t.BrandName, status: "failed",
              progress: null, error: live.Error ?? "Task failed.",
            });
          } else {
            setImportJob({
              taskId: t.Id, projectId: t.ProjectId ?? "", fileName: t.FileName ?? t.BrandName ?? "File",
              taskType: t.TaskType, brandName: t.BrandName, status: "processing",
              progress: live.Progress
                ? { current: live.Progress.Current, total: live.Progress.Total, percent: live.Progress.Percent }
                : t.ProgressTotal > 0
                  ? { current: t.ProgressCurrent, total: t.ProgressTotal, percent: Math.round((t.ProgressCurrent / t.ProgressTotal) * 100) }
                  : null,
            });
          }
        }
      } catch { /* network not ready */ }
    })();
    return () => { cancelled = true; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ── Manage per-job polling ──────────────────────────────────────────────
  useEffect(() => {
    const currentIds = new Set(importJobs.map((j) => j.taskId));

    // Clear timers for jobs no longer in state
    for (const [id, timer] of pollsRef.current) {
      if (!currentIds.has(id)) { clearTimeout(timer as unknown as ReturnType<typeof setTimeout>); pollsRef.current.delete(id); }
    }

    // Start a poll for each new processing job
    for (const job of importJobs) {
      if (job.status !== "processing" || pollsRef.current.has(job.taskId)) continue;

      const taskId = job.taskId;

      const runPoll = async () => {
        try {
          const s = await importService.getTaskStatus(taskId);
          const cur = useImportJobStore.getState().importJobs.find((j) => j.taskId === taskId);
          if (!cur) { return false; }

          const upper = s.Status?.toUpperCase();
          if ((upper === "PROGRESS" || upper === "STARTED") && s.Progress) {
            updateImportJob(taskId, {
              progress: { current: s.Progress.Current, total: s.Progress.Total, percent: s.Progress.Percent, stage: s.Progress.Stage ?? undefined },
            });
          } else if (upper === "DELETING" || upper === "DELETE_COMPLETE") {
            updateImportJob(taskId, {
              status: "processing",
              progress: { current: 0, total: 0, percent: 0, stage: `${upper === "DELETING" ? "Deleting old records…" : "Delete complete"}` },
            });
          }
          else if (upper === "SUCCESS") {
            const rawResult = s.Result ?? null;
            const result = rawResult
              ? { inserted: rawResult.inserted ?? 0, updated: rawResult.updated ?? 0, rejected: rawResult.rejected ?? 0, errors: rawResult.errors ?? 0 }
              : undefined;
            updateImportJob(taskId, {
              status: "success",
              progress: { current: cur.progress?.total ?? 1, total: cur.progress?.total ?? 1, percent: 100 },
              ...(result ? { result } : {}),
            });
            notifyJobCompleted();
            const t = setTimeout(() => removeImportJob(taskId), DISMISS_AFTER_MS);
            dismissesRef.current.set(taskId, t);
            return false;
          } else if (upper === "FAILURE") {
            updateImportJob(taskId, { status: "failed", progress: null, error: s.Error ?? "Import failed." });
            const t = setTimeout(() => removeImportJob(taskId), DISMISS_AFTER_MS);
            dismissesRef.current.set(taskId, t);
            return false;
          }
        } catch { /* network hiccup — keep polling */ }
        return true;
      };

      // Exponential-backoff polling via setTimeout chain
      let delay = POLL_INITIAL_MS;

      const scheduleNext = () => {
        const timeout = setTimeout(async () => {
          const shouldContinue = await runPoll();
          if (shouldContinue && pollsRef.current.has(taskId)) {
            delay = Math.min(delay * POLL_MULTIPLIER, POLL_MAX_MS);
            scheduleNext();
          } else {
            pollsRef.current.delete(taskId);
          }
        }, delay);
        // Store the timeout id so it can be cleared on unmount / job removal
        pollsRef.current.set(taskId, timeout as unknown as ReturnType<typeof setInterval>);
      };

      // Mark as in-flight BEFORE the async call so re-renders triggered by
      // updateImportJob don't start a second polling chain for the same job.
      pollsRef.current.set(taskId, -1 as unknown as ReturnType<typeof setInterval>);

      // Run once immediately on mount/creation so the UI updates instantly
      runPoll().then((shouldContinue) => {
        if (shouldContinue) scheduleNext();
        else pollsRef.current.delete(taskId);
      });
    }

    // Auto-dismiss jobs that were hydrated already-done (no existing dismiss timer)
    for (const job of importJobs) {
      if (job.status === "processing" || dismissesRef.current.has(job.taskId)) continue;
      const t = setTimeout(() => removeImportJob(job.taskId), DISMISS_AFTER_MS);
      dismissesRef.current.set(job.taskId, t);
    }
  }, [importJobs, updateImportJob, removeImportJob]);

  // ── Cleanup on unmount ──────────────────────────────────────────────────
  useEffect(() => () => {
    for (const timer of pollsRef.current.values()) clearTimeout(timer as unknown as ReturnType<typeof setTimeout>);
    for (const to of dismissesRef.current.values()) clearTimeout(to);
  }, []);

  if (importJobs.length === 0) return null;

  return (
    <div
      ref={panelRef}
      onMouseDown={handleMouseDown}
      style={pos
        ? { position: "fixed", left: pos.x, top: pos.y, cursor: "grab" }
        : { position: "fixed", top: 16, right: 16, cursor: "grab" }}
      className="z-[100] flex flex-col gap-2 select-none cursor-pointer"
      role="status"
      aria-live="polite"
    >
      {importJobs.map((job) => (
        <JobCard
          key={job.taskId}
          job={job}
          onDismiss={() => {
            clearTimeout(dismissesRef.current.get(job.taskId));
            dismissesRef.current.delete(job.taskId);
            removeImportJob(job.taskId);
          }}
        />
      ))}
    </div>
  );
}

  