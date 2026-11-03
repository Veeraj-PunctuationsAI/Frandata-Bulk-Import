import api from "../lib/axios";
import { BrandListResponse, BrandResponse, RecordsListResponse } from "../types";

const normalizeFileType = (ft?: string): string | undefined => {
  if (!ft) return undefined;
  return ft.replace(/-/g, "_");
};

export const brandService = {
  listBrands: async (params?: {
    skip?: number;
    limit?: number;
    file_type?: string;
    search?: string;
    sort_by?: string;
    sort_dir?: "asc" | "desc";
  }): Promise<BrandListResponse> => {
    const finalParams = params
      ? { ...params, file_type: normalizeFileType(params.file_type) }
      : undefined;
    const res = await api.get("/brands/", { params: finalParams });
    return res.data;
  },

  getBrand: async (brandName: string, fileType?: string): Promise<BrandResponse> => {
    const params = fileType ? { file_type: normalizeFileType(fileType) } : undefined;
    const res = await api.get(`/brands/${encodeURIComponent(brandName)}`, { params });
    return res.data;
  },

  getBrandOutcomeStats: async (brandName: string, fileType?: string): Promise<{ Outcome: string; MatchType: string; ReviewStatus: string; Count: number }[]> => {
    const params = fileType ? { file_type: normalizeFileType(fileType) } : undefined;
    const res = await api.get(`/brands/${encodeURIComponent(brandName)}/outcome-stats`, { params });
    return res.data;
  },

  getBrandProjects: async (brandName: string, fileType?: string): Promise<any[]> => {
    const params = fileType ? { file_type: normalizeFileType(fileType) } : undefined;
    const res = await api.get(`/brands/${encodeURIComponent(brandName)}/projects`, { params });
    return res.data;
  },

  getBrandRecords: async (
    brandName: string,
    params?: {
      file_type?: string;
      sub_type?: string;
      search?: string;
      search_field?: string;
      match_type?: string;
      review_status?: string;
      outcome?: string;
      sort_by?: string;
      sort_dir?: "asc" | "desc";
      exclude_approved?: boolean;
      exclude_applied?: boolean;
      skip?: number;
      limit?: number;
      with_matched_franchisee_id?: boolean;
      project_id?: string;
      db_only?: boolean;
      score_filters?: string;
    },
  ): Promise<RecordsListResponse> => {
    const finalParams = params
      ? { ...params, file_type: normalizeFileType(params.file_type) }
      : undefined;
    const res = await api.get(`/brands/${encodeURIComponent(brandName)}/records`, { params: finalParams });
    return res.data;
  },

  deleteBrand: async (brandName: string, fileType?: string): Promise<void> => {
    const params = fileType ? { file_type: normalizeFileType(fileType) } : undefined;
    await api.delete(`/brands/${encodeURIComponent(brandName)}`, { params });
  },

  completeBrand: async (
    brandName: string,
    fileType?: string,
  ): Promise<{ BrandName: string; FileType?: string; CompletedCount: number }> => {
    const params = fileType ? { file_type: normalizeFileType(fileType) } : undefined;
    const res = await api.post(`/brands/${encodeURIComponent(brandName)}/complete`, null, { params });
    return res.data;
  },

  downloadReport: async (brandName: string, fileType?: string): Promise<void> => {
    const params = fileType ? { file_type: normalizeFileType(fileType) } : undefined;
    const res = await api.get(
      `/brands/${encodeURIComponent(brandName)}/report`,
      { responseType: "blob", params },
    );

    const url = URL.createObjectURL(new Blob([res.data]));
    const a   = document.createElement("a");
    a.href    = url;
    a.download = res.headers["content-disposition"]
      ?.match(/filename="?([^"]+)"?/)?.[1] ?? `${brandName}_report.xlsx`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  },
};
