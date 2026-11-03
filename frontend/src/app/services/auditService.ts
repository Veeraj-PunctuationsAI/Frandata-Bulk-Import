import api from "../lib/axios";
import { AuditLog, ChangeLogResponse, DashboardStats, LiveUnitContactRow, ReportData, SystemLog } from "../types";

export const auditService = {
  getLogs: async (params?: {
    project_id?: string;
    franchisee_id?: number;
    user_id?: string;
    action?: string;
    skip?: number;
    limit?: number;
  }): Promise<AuditLog[]> => {
    const res = await api.get("/audit/logs", { params });
    const data = res.data;
    if (Array.isArray(data)) return data;
    if (data?.results && Array.isArray(data.results)) return data.results;
    if (data?.Items  && Array.isArray(data.Items))   return data.Items;
    if (data?.items  && Array.isArray(data.items))   return data.items;
    if (data?.logs   && Array.isArray(data.logs))    return data.logs;
    return [];
  },

  getLogsPaginated: async (params?: {
    project_id?: string;
    franchisee_id?: number;
    user_id?: string;
    action?: string;
    search?: string;
    fruns?: number;
    date_from?: string;
    date_to?: string;
    skip?: number;
    limit?: number;
  }): Promise<{ Items: AuditLog[]; Total: number }> => {
    const res = await api.get("/audit/logs", { params });
    const data = res.data;
    return {
      Items: data?.Items || [],
      Total: data?.Total || 0,
    };
  },

  getLogActions: async (): Promise<string[]> => {
    const res = await api.get("/audit/logs/actions");
    return Array.isArray(res.data) ? res.data : [];
  },

  getSystemLogsPaginated: async (params?: {
    level?: string;
    service?: string;
    event_type?: string;
    search?: string;
    date_from?: string;
    date_to?: string;
    skip?: number;
    limit?: number;
  }): Promise<{ Items: SystemLog[]; Total: number }> => {
    const res = await api.get("/audit/system-logs", { params });
    const data = res.data;
    return {
      Items: data?.Items || [],
      Total: data?.Total || 0,
    };
  },

  getLiveUnitContactsPaginated: async (params?: {
    skip?: number;
    limit?: number;
  }): Promise<{ Items: LiveUnitContactRow[]; Total: number }> => {
    const res = await api.get("/audit/live-unit-contacts", { params });
    const data = res.data;
    return {
      Items: data?.Items || [],
      Total: data?.Total || 0,
    };
  },



  getDashboard: async (params?: { date_from?: string; date_to?: string }): Promise<DashboardStats> => {
    const res = await api.get("/audit/dashboard", { params });
    return res.data;
  },

  getReport: async (dateFrom?: string, dateTo?: string): Promise<ReportData> => {
    const params: Record<string, string> = {};
    if (dateFrom) params.date_from = dateFrom;
    if (dateTo)   params.date_to   = dateTo;
    const res = await api.get("/audit/report", { params });
    return res.data;
  },

  getChangeLogs: async (params?: any): Promise<ChangeLogResponse[]> => {
    const res = await api.get("/audit/logs", { params });
    const data = res.data;
    if (Array.isArray(data)) return data;
    if (data?.results && Array.isArray(data.results)) return data.results;
    if (data?.Items  && Array.isArray(data.Items))   return data.Items;
    if (data?.items  && Array.isArray(data.items))   return data.items;
    if (data?.logs   && Array.isArray(data.logs))    return data.logs;
    return [];
  },

  exportReport: async (dateFrom?: string, dateTo?: string): Promise<Blob> => {
    const params: Record<string, string> = {};
    if (dateFrom) params.date_from = dateFrom;
    if (dateTo)   params.date_to   = dateTo;
    const res = await api.get("/audit/report/export", { params, responseType: "blob" });
    return res.data;
  },

  exportAppliedSummary: async (dateFrom?: string, dateTo?: string): Promise<Blob> => {
    const params: Record<string, string> = {};
    if (dateFrom) params.date_from = dateFrom;
    if (dateTo)   params.date_to   = dateTo;
    const res = await api.get("/audit/report/applied-summary/export", { params, responseType: "blob" });
    return res.data;
  },

  exportComparison: async (date1: string, date2: string): Promise<Blob> => {
    const params = { date1, date2 };
    const res = await api.get("/audit/report/comparison", { params, responseType: "blob" });
    return res.data;
  },
};
