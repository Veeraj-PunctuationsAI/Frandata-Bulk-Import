// Re-export from the Zustand store so existing components using useAuth() keep working
export { useAuthStore as useAuth } from "../store/authStore";
