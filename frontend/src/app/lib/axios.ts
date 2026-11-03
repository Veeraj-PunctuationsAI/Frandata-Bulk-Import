import axios from "axios";
import { useAuthStore } from "../store/authStore";
import { toast } from "sonner";
import { history } from "./history";

let isUnauthorized = false;
const activeControllers = new Set<AbortController>();

const api = axios.create({
  baseURL: "/api/v1",
  headers: { "Content-Type": "application/json" },
});

// Attach JWT from store on every request
api.interceptors.request.use((config) => {
  if (config.url === "/auth/login") {
    isUnauthorized = false;
  }

  if (isUnauthorized && config.url !== "/auth/login") {
    return Promise.reject(new axios.Cancel("Session expired. Request blocked."));
  }

  const token = useAuthStore.getState().token;
  if (!token && config.url !== "/auth/login") {
    return Promise.reject(new axios.Cancel("No auth token. Request blocked."));
  }

  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }

  // Track in-flight request to allow aborting on 401
  const controller = new AbortController();
  config.signal = controller.signal;
  (config as any)._controller = controller;
  activeControllers.add(controller);

  return config;
});

// Handle 401 → log out; 404 → error page; other errors → show toast
api.interceptors.response.use(
  (res) => {
    const controller = (res.config as any)?._controller;
    if (controller) {
      activeControllers.delete(controller);
    }
    return res;
  },
  (error) => {
    const controller = (error.config as any)?._controller;
    if (controller) {
      activeControllers.delete(controller);
    }

    const status = error.response?.status;
    if (status === 401) {
      isUnauthorized = true;
      useAuthStore.getState().logout();

      // Abort all other in-flight requests immediately
      activeControllers.forEach((c) => {
        try {
          c.abort();
        } catch {
          // ignore
        }
      });
      activeControllers.clear();

      if (window.location.pathname !== "/login") {
        history.navigate("/login");
      }
    } else if (status === 404) {
      history.navigate("/not-found");
    } else if (status && status !== 422) {
      const detail = error.response?.data?.detail;

      const message =
        typeof detail === "string"
          ? detail
          : Array.isArray(detail)
          ? detail.map((d) => d.msg ?? String(d)).join(", ")
          : `Error ${status}`;

      toast.error(message);
    }

    return Promise.reject(error);
  }
);

export default api;