import api from "../lib/axios";
import {
  ActiveTaskResponse, AnalyzeResponse, ProjectListResponse, ProjectResponse, RecordsListResponse, TaskStatusResponse,
} from "../types";

const normalizeFileType = (ft?: string): string | undefined => {
  if (!ft) return undefined;
  return ft.replace(/-/g, "_");
};

export const importService = {
  analyze: async (
    file: File, fileType: string, sheetName?: string, subType?: string, groupByHqPhone?: boolean,
  ): Promise<AnalyzeResponse> => {
    const form = new FormData();
    form.append("file", file);
    form.append("file_type", normalizeFileType(fileType) ?? fileType);
    if (sheetName) form.append("sheet_name", sheetName);
    if (subType)   form.append("sub_type", subType);
    if (groupByHqPhone) form.append("group_by_hq_phone", "true");
    const res = await api.post("/imports/analyze", form, {
      headers: { "Content-Type": "multipart/form-data" },
    });
    return res.data;
  },

  downloadTemplate: async (fileType: string, subType?: string): Promise<{ blob: Blob; filename: string }> => {
    const ft = normalizeFileType(fileType) ?? fileType;
    const res = await api.get("/imports/template", {
      params: { file_type: ft, ...(subType ? { sub_type: subType } : {}) },
      responseType: "blob",
    });
    return { blob: res.data, filename: `${ft}${subType ? `_${subType}` : ""}_template.xlsx` };
  },

  process: async (
    projectId: string,
    sheetName?: string | null,
  ): Promise<{ TaskId: string; ProjectId: string; Message: string }> => {
    const res = await api.post("/imports/process", {
      ProjectId: projectId,
      SheetName: sheetName ?? null,
    });
    return res.data;
  },

  listProjects: async (
    skip = 0,
    limit = 20,
    filters?: { status?: string; file_type?: string; search?: string; sort_by?: string; sort_dir?: "asc" | "desc" },
  ): Promise<ProjectListResponse> => {
    const params: Record<string, any> = { skip, limit };
    if (filters?.status)    params.status    = filters.status;
    if (filters?.file_type) params.file_type = normalizeFileType(filters.file_type);
    if (filters?.search)    params.search    = filters.search;
    if (filters?.sort_by)   params.sort_by   = filters.sort_by;
    if (filters?.sort_dir)  params.sort_dir  = filters.sort_dir;
    const res = await api.get("/imports/", { params });
    return { Items: res.data?.Items ?? [], Total: res.data?.Total ?? 0 };
  },

  getProject: async (projectId: string): Promise<ProjectResponse> => {
    const res = await api.get(`/imports/${projectId}`);
    return res.data;
  },

  deleteProject: async (projectId: string): Promise<{ TaskId: string; ProjectId: string; Message: string }> => {
    const res = await api.delete(`/imports/${projectId}`);
    return res.data;
  },

  cancelProjectImport: async (projectId: string): Promise<{ message: string }> => {
    const res = await api.post(`/imports/${projectId}/cancel`);
    return res.data;
  },

  applyProject: async (
    projectId: string,
    payload?: { RecordIds?: number[]; Outcomes?: string[]; MatchTypes?: string[]; Brands?: string[]; ScoreFilters?: string[] },
    sync: boolean = false
  ): Promise<any> => {
    const res = await api.post(`/imports/${projectId}/apply`, payload, { params: { sync } });
    return res.data;
  },

  getProjectOutcomeStats: async (projectId: string): Promise<{ Outcome: string; MatchType: string; ReviewStatus: string; Count: number }[]> => {
    const res = await api.get(`/imports/${projectId}/outcome-stats`);
    return res.data;
  },


  applyBrand: async (
    brandName: string,
    fileType?: string,
    payload?: { RecordIds?: number[]; Outcomes?: string[]; MatchTypes?: string[]; ScoreFilters?: string[] },
    sync: boolean = false
  ): Promise<any> => {
    const params: any = {};
    if (fileType) params.file_type = normalizeFileType(fileType);
    if (sync) params.sync = true;
    const res = await api.post(`/brands/${encodeURIComponent(brandName)}/apply`, payload, { params });
    return res.data;
  },

  downloadProjectFile: async (projectId: string): Promise<{ url: string; filename: string }> => {
    const res = await api.get(`/imports/${projectId}/download-url`);
    return res.data;
  },

  downloadFileByUrl: async (url: string): Promise<Blob> => {
    const res = await api.get(url, { responseType: "blob" });
    return res.data;
  },

  refreshMatching: async (projectId: string): Promise<{ TaskId: string; ProjectId: string; Message: string }> => {
    const res = await api.post(`/imports/${projectId}/refresh-matching`);
    return res.data;
  },

  getRecords: async (
    projectId: string,
    params?: {
      search?: string;
      search_field?: string;
      match_type?: string;
      review_status?: string;
      outcome?: string;
      brand_name?: string;
      fruns?: number;
      sort_by?: string;
      sort_dir?: "asc" | "desc";
      exclude_approved?: boolean;
      exclude_applied?: boolean;
      skip?: number;
      limit?: number;
      with_matched_franchisee_id?: boolean;
      db_only?: boolean;
      score_filters?: string;
    },
  ): Promise<RecordsListResponse> => {
    const res = await api.get(`/imports/${projectId}/records`, { params });
    return res.data;
  },

  getProjectBrands: async (projectId: string): Promise<{ BrandName: string | null; Fruns: number | null; Count: number }[]> => {
    const res = await api.get(`/imports/${projectId}/brands`);
    return res.data;
  },

  getTaskStatus: async (taskId: string): Promise<TaskStatusResponse> => {
    const res = await api.get(`/imports/tasks/${taskId}/status`);
    const data: TaskStatusResponse = res.data;
    data.Status = data.Status?.toUpperCase();
    return data;
  },

  getActiveTasks: async (): Promise<ActiveTaskResponse[]> => {
    const res = await api.get("/imports/tasks/active");
    return res.data ?? [];
  },

  exportProject: async (projectId: string): Promise<void> => {
    const res = await api.get(`/imports/${projectId}/export`, {
      responseType: "blob",
    });
    const url = URL.createObjectURL(new Blob([res.data], {
      type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }));
    const a = document.createElement("a");
    const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    a.href = url;
    a.download = `${projectId}_export_${ts}.xlsx`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  },
};
