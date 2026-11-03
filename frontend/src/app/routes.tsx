import { createBrowserRouter } from "react-router";
import AppLayout from "./components/layout/AppLayout";
import ProtectedRoute from "./components/layout/ProtectedRoute";
import Dashboard from "./pages/Dashboard";
import ProjectsPage from "./pages/ProjectsPage";
import BrandsPage from "./pages/BrandsPage";
import BrandRecordsPage from "./pages/BrandRecordsPage";
import ProjectRecordsPage from "./pages/ProjectRecordsPage";
import ReportPage from "./pages/ReportPage";
import Settings from "./pages/Settings";
import LoginPage from "./pages/LoginPage";
import ForgotPasswordPage from "./pages/ForgotPasswordPage";
import ResetPasswordPage from "./pages/ResetPasswordPage";
import ProfilePage from "./pages/ProfilePage";
import AccessDeniedPage from "./pages/AccessDeniedPage";
import ErrorPage from "./pages/ErrorPage";

export const router = createBrowserRouter([
  // Public routes
  { path: "/login",            Component: LoginPage,           errorElement: <ErrorPage /> },
  { path: "/forgot-password",  Component: ForgotPasswordPage,  errorElement: <ErrorPage /> },
  { path: "/reset-password",   Component: ResetPasswordPage,   errorElement: <ErrorPage /> },

  // Protected app shell
  {
    path: "/",
    element: (
      <ProtectedRoute>
        <AppLayout />
      </ProtectedRoute>
    ),
    errorElement: <ErrorPage />,
    children: [
      { index: true,                             Component: Dashboard },
      { path: "projects",                        Component: ProjectsPage },
      { path: "brands",                           Component: BrandsPage },
      { path: "operations/:fileType",             Component: BrandsPage },
      { path: "brands/:brandName",                 Component: BrandRecordsPage },
      { path: "projects/:projectId",              Component: ProjectRecordsPage },
      {
        path: "report",
        element: (
          <ProtectedRoute requiredRoles={["admin"]}>
            <ReportPage />
          </ProtectedRoute>
        ),
      },
      {
        path: "settings",
        element: (
          <ProtectedRoute requiredRoles={["admin"]}>
            <Settings />
          </ProtectedRoute>
        ),
      },
      { path: "profile",        Component: ProfilePage },
      { path: "access-denied",  Component: AccessDeniedPage },
      { path: "not-found",      Component: ErrorPage },
      { path: "*",              element: <ErrorPage /> },
    ],
  },
]);
