import api from "../lib/axios";
import {
  RecordResponse,
  ReviewRecordRequest,
  ReviewQueueResponse,
} from "../types";

export const reviewService = {
  getQueue: async (
    projectId: string,
    params?: {
      match_type?: string;
      review_status?: string;
      outcome?: string;
      search?: string;
      skip?: number;
      limit?: number;
    },
  ): Promise<ReviewQueueResponse> => {
    const res = await api.get(`/review/${projectId}/queue`, { params });
    return res.data;
  },

  reviewRecord: async (recordId: number, data: ReviewRecordRequest): Promise<RecordResponse> => {
    const res = await api.patch(`/review/records/${recordId}`, data);
    return res.data;
  },

  getRecord: async (recordId: number): Promise<RecordResponse> => {
    const res = await api.get(`/review/records/${recordId}`);
    return res.data;
  },
};
