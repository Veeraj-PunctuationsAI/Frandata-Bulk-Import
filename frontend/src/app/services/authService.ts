import api from "../lib/axios";
import { LoginRequest, TokenResponse, User } from "../types";

export const authService = {
  login: async (data: LoginRequest): Promise<TokenResponse> => {
    const res = await api.post<TokenResponse>("/auth/login", data);
    return res.data;
  },

  getMe: async (): Promise<User> => {
    const res = await api.get<User>("/auth/me");
    return res.data;
  },

  updateProfile: async (name: string): Promise<User> => {
    const res = await api.patch<User>("/auth/me", { Name: name });
    return res.data;
  },

  changePassword: async (currentPassword: string, newPassword: string): Promise<void> => {
    await api.post("/auth/change-password", {
      current_password: currentPassword,
      new_password: newPassword,
    });
  },
};
