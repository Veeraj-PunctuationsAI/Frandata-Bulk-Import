import { Navigate, useLocation } from "react-router";
import { useAuthStore } from "../../store/authStore";
import { UserRole } from "../../types";

interface Props {
  children: React.ReactNode;
  requiredRoles?: UserRole[];
}

export default function ProtectedRoute({ children, requiredRoles }: Props) {
  const { isAuthenticated, user } = useAuthStore();
  const location = useLocation();

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  if (requiredRoles && user && !requiredRoles.includes(user.Role)) {
    return <Navigate to="/access-denied" replace />;
  }

  return <>{children}</>;
}
