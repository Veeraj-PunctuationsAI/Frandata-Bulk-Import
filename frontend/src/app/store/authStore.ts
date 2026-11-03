import { create } from "zustand";
import { persist } from "zustand/middleware";
import { User, UserRole } from "../types";

interface AuthState {
  user: User | null;
  token: string | null;
  isAuthenticated: boolean;

  // Actions
  login: (user: User, token: string) => void;
  logout: () => void;
  updateUser: (user: User) => void;
  hasPermission: (permission: string) => boolean;
  hasRole: (...roles: UserRole[]) => boolean;
}

const rolePermissions: Record<UserRole, string[]> = {
  uploader: ["upload", "view-results", "view-review"],
  reviewer: ["upload", "view-results", "view-review", "review", "edit-records"],
  admin: [
    "upload",
    "view-results",
    "view-review",
    "review",
    "edit-records",
    "settings",
    "user-management",
    "configure",
    "view-audit",
  ],
};

export const useAuthStore = create<AuthState>()(
  persist(
    (set, get) => ({
      user: null,
      token: null,
      isAuthenticated: false,

      login: (user, token) =>
        set({ user, token, isAuthenticated: true }),

      logout: () =>
        set({ user: null, token: null, isAuthenticated: false }),

      updateUser: (user) =>
        set({ user }),

      hasPermission: (permission) => {
        const { user } = get();
        if (!user) return false;
        return rolePermissions[user.Role]?.includes(permission) ?? false;
      },

      hasRole: (...roles) => {
        const { user } = get();
        if (!user) return false;
        return roles.includes(user.Role);
      },
    }),
    {
      name: "auth-storage",
      partialize: (state) => ({
        user: state.user,
        token: state.token,
        isAuthenticated: state.isAuthenticated,
      }),
    },
  ),
);
