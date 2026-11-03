import api from "../lib/axios";
import { User, UserCreate, UserUpdate } from "../types";

export const userService = {
  listUsers: async (skip = 0, limit = 50): Promise<User[]> => {
    const res = await api.get("/users/", { params: { skip, limit } });
    return res.data;
  },

  createUser: async (data: UserCreate): Promise<User> => {
    const res = await api.post("/users/", data);
    return res.data;
  },

  getUser: async (userId: string): Promise<User> => {
    const res = await api.get(`/users/${userId}`);
    return res.data;
  },

  updateUser: async (userId: string, data: UserUpdate): Promise<User> => {
    const res = await api.patch(`/users/${userId}`, data);
    return res.data;
  },

  deleteUser: async (userId: string): Promise<void> => {
    await api.delete(`/users/${userId}`);
  },

  getPreferences: async (): Promise<Record<string, any>> => {
    const res = await api.get("/users/me/preferences");
    return res.data || {};
  },

  updatePreferences: async (preferences: Record<string, any>): Promise<Record<string, any>> => {
    const res = await api.put("/users/me/preferences", { preferences });
    return res.data || {};
  },
};

export const userPreferencesService = {
  getPreferences: userService.getPreferences,
  updatePreferences: userService.updatePreferences,
};
