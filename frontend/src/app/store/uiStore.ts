import { create } from "zustand";
import { persist } from "zustand/middleware";
import { userPreferencesService } from "../services/userService";

let syncTimer: any = null;

// ── Persisted UI preferences ──────────────────────────────────────────────────

interface UIPrefsState {
  brandsView: "grid" | "list";
  setBrandsView: (v: "grid" | "list") => void;
  // persisted map of grid keys to array of hidden column field ids
  hiddenColumns: Record<string, string[]>;
  setHiddenColumns: (gridKey: string, cols: string[]) => void;
  // persisted map of file-type keys to AG Grid column state arrays (position, width, etc.)
  columnState: Record<string, any[]>;
  setColumnState: (fileTypeKey: string, state: any[]) => void;
}

export const useUIStore = create<UIPrefsState>()(
  persist(
    (set) => ({
      brandsView: "list",
      setBrandsView: (v) => set({ brandsView: v }),
      hiddenColumns: {},
      setHiddenColumns: (gridKey: string, cols: string[]) => set((s) => ({ hiddenColumns: { ...s.hiddenColumns, [gridKey]: cols } })),
      columnState: {},
      setColumnState: (fileTypeKey: string, state: any[]) =>
        set((s) => {
          const nextState = { ...s.columnState, [fileTypeKey]: state };
          if (syncTimer) clearTimeout(syncTimer);
          syncTimer = setTimeout(() => {
            userPreferencesService.updatePreferences({ columnState: nextState }).catch(() => {});
          }, 1000);
          return { columnState: nextState };
        }),
    }),
    { name: "ui-prefs" }
  )
);

export const loadUserPreferencesFromBackend = async () => {
  try {
    const prefs = await userPreferencesService.getPreferences();
    if (prefs && prefs.columnState) {
      useUIStore.setState((s) => ({
        columnState: { ...s.columnState, ...prefs.columnState },
      }));
    }
  } catch {
    // ignore network errors / fallback to localStorage
  }
};


// ── Ephemeral import-job state (never persisted) ──────────────────────────────
// On page refresh this resets to []; ImportProgressToast re-hydrates it
// from GET /imports/tasks/active.

export interface ImportJob {
  taskId: string;
  projectId: string;
  fileName: string;
  taskType: "import" | "apply" | string;
  brandName?: string | null;
  status: "processing" | "success" | "failed";
  progress: { current: number; total: number; percent: number; stage?: string } | null;
  error?: string;
  result?: { inserted: number; updated: number; rejected: number; errors: number };
}

interface ImportJobState {
  importJobs: ImportJob[];
  /** Timestamp (Date.now()) of the last job that reached "success". Pages subscribe to re-fetch. */
  lastJobCompletedAt: number;
  /** Call this whenever any job transitions to success. */
  notifyJobCompleted: () => void;
  /** Upsert a job by taskId (backward-compat name). */
  setImportJob: (job: ImportJob) => void;
  removeImportJob: (taskId: string) => void;
  updateImportJob: (taskId: string, update: Partial<Omit<ImportJob, "taskId">>) => void;
}

export const useImportJobStore = create<ImportJobState>()((set) => ({
  importJobs: [],
  lastJobCompletedAt: 0,
  notifyJobCompleted: () => set({ lastJobCompletedAt: Date.now() }),
  setImportJob: (job) =>
    set((s) => ({
      importJobs: s.importJobs.some((j) => j.taskId === job.taskId)
        ? s.importJobs.map((j) => (j.taskId === job.taskId ? job : j))
        : [...s.importJobs, job],
    })),
  removeImportJob: (taskId) =>
    set((s) => ({ importJobs: s.importJobs.filter((j) => j.taskId !== taskId) })),
  updateImportJob: (taskId, update) =>
    set((s) => ({
      importJobs: s.importJobs.map((j) =>
        j.taskId === taskId ? { ...j, ...update } : j
      ),
    })),
}));
