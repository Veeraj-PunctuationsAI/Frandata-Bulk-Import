import { Card, CardContent } from "../ui/card";
import { ReportData } from "../../types";
import { Building2, Clock, CheckCircle2, XCircle, TrendingUp, FileText } from "lucide-react";

interface ReportStatsProps {
  report: ReportData | null;
  loading: boolean;
}

export default function ReportStats({ report, loading }: ReportStatsProps) {
  const cards = [
    { title: "Total Projects", value: report?.TotalProjects, icon: FileText,     color: "text-indigo-600", bg: "bg-indigo-50" },
    { title: "Total Brands",   value: report?.TotalBrands,   icon: Building2,    color: "text-blue-600",   bg: "bg-blue-50" },
    { title: "Total Records",  value: report?.TotalRecords,  icon: TrendingUp,   color: "text-purple-600", bg: "bg-purple-50" },
    { title: "Pending Review", value: report?.TotalPending,  icon: Clock,        color: "text-yellow-600", bg: "bg-yellow-50" },
    { title: "Approved",       value: report?.TotalApproved, icon: CheckCircle2, color: "text-green-600",  bg: "bg-green-50" },
    { title: "Rejected",       value: report?.TotalRejected, icon: XCircle,      color: "text-red-600",    bg: "bg-red-50" },
  ];

  return (
    <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 lg:gap-4">
      {cards.map(({ title, value, icon: Icon, color, bg }) => (
        <div key={title} className="rounded-xl border border-border bg-white dark:bg-background shadow-sm p-4 lg:p-5">
          <div className={`${bg} p-2 rounded-lg w-fit mb-3`}>
            <Icon className={`size-5 ${color}`} />
          </div>
          <div className={`text-xl lg:text-2xl font-bold text-foreground mb-0.5 ${loading ? "opacity-40 animate-pulse" : ""}`}>
            {value != null ? value.toLocaleString() : "—"}
          </div>
          <div className="text-xs font-medium text-muted-foreground">{title}</div>
        </div>
      ))}
    </div>
  );
}
