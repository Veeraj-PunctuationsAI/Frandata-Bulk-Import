import { useRouteError, isRouteErrorResponse, useNavigate, useLocation } from "react-router";
import { Button } from "../components/ui/button";
import { AlertCircle, Home, ArrowLeft } from "lucide-react";

export default function ErrorPage() {
  const error = useRouteError();
  const navigate = useNavigate();
  const location = useLocation();

  let title = "Something went wrong";
  let description = "An unexpected error occurred. Please try again.";
  let status: number | null = null;

  if (isRouteErrorResponse(error)) {
    status = error.status;
    if (error.status === 404) {
      title = "Page not found";
      description = "The page you're looking for doesn't exist or has been moved.";
    } else if (error.status === 403) {
      title = "Access denied";
      description = "You don't have permission to view this page.";
    } else {
      title = `Error ${error.status}`;
      description = error.statusText || description;
    }
  } else if (error instanceof Error) {
    description = error.message;
  } else if (!error && location.pathname.endsWith("/not-found")) {
    // Navigated here programmatically (e.g. API returned 404)
    status = 404;
    title = "Not Found";
    description = "The requested resource could not be found.";
  }

  return (
    <div className="min-h-screen bg-muted/50 flex items-center justify-center p-6">
      <div className="max-w-md w-full text-center space-y-6">
        <div className="flex justify-center">
          <div className="p-4 bg-red-100 rounded-full">
            <AlertCircle className="size-12 text-red-500" />
          </div>
        </div>

        {status && (
          <div className="text-6xl font-bold text-muted-foreground">{status}</div>
        )}

        <div>
          <h1 className="text-2xl font-bold text-foreground mb-2">{title}</h1>
          <p className="text-muted-foreground text-sm">{description}</p>
        </div>

        <div className="flex gap-3 justify-center">
          <Button variant="outline" onClick={() => navigate(-1)} className="gap-2">
            <ArrowLeft className="size-4" /> Go back
          </Button>
          <Button onClick={() => navigate("/")} className="gap-2">
            <Home className="size-4" /> Dashboard
          </Button>
        </div>
      </div>
    </div>
  );
}
