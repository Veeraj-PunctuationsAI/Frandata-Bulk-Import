import { useNavigate } from "react-router";
import { ShieldX, ArrowLeft } from "lucide-react";
import { Button } from "../components/ui/button";

export default function AccessDeniedPage() {
  const navigate = useNavigate();
  return (
    <div className="flex flex-col items-center justify-center min-h-[60vh] text-center p-8">
      <div className="bg-red-50 p-5 rounded-full mb-5">
        <ShieldX className="size-12 text-red-500" />
      </div>
      <h1 className="text-2xl font-bold text-foreground mb-2">Access Denied</h1>
      <p className="text-muted-foreground max-w-sm mb-6">
        You don't have permission to view this page. Contact your administrator if you think this
        is a mistake.
      </p>
      <Button variant="outline" onClick={() => navigate(-1)} className="gap-2">
        <ArrowLeft className="size-4" /> Go Back
      </Button>
    </div>
  );
}
