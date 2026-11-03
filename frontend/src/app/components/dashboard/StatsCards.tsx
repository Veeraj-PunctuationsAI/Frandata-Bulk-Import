import { useNavigate } from "react-router";
import { Card, CardContent } from "../ui/card";
import { Skeleton } from "../ui/skeleton";
import { cn } from "../ui/utils";
import { Folders, FolderOpen, ArrowUpRight } from "lucide-react";
import { DashboardStats } from "../../types";

interface StatsCardsProps {
  stats: DashboardStats | null;
  loading: boolean;
}

const CARDS = [
  {
    key: "TotalBatches" as const,
    title: "Total Projects",
    subtitle: "Imported in the selected range",
    icon: Folders,
    iconStyle: "bg-primary/10 text-primary",
    href: "/projects",
  },
  {
    key: "OpenProjects" as const,
    title: "Open Projects",
    subtitle: "Processing, in review or failed",
    icon: FolderOpen,
    iconStyle: "bg-amber-50 text-amber-600",
    href: "/projects?status=review",
  },
];

export default function StatsCards({ stats, loading }: StatsCardsProps) {
  const navigate = useNavigate();
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:gap-4">
      {CARDS.map(({ key, title, subtitle, icon: Icon, iconStyle, href }) => {
        const value = stats?.[key];
        return (
          <Card
            key={key}
            role="link"
            tabIndex={0}
            aria-label={`${title}: view projects`}
            onClick={() => navigate(href)}
            onKeyDown={(e) => { if (e.key === "Enter") navigate(href); }}
            className="group cursor-pointer border-border shadow-sm outline-none transition-all duration-150 hover:border-primary/50 hover:shadow-md focus-visible:ring-[3px] focus-visible:ring-ring/40"
          >
            <CardContent className="flex items-center gap-4 p-5">
              <span className={cn("flex size-12 shrink-0 items-center justify-center rounded-xl", iconStyle)}>
                <Icon className="size-6" />
              </span>
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-muted-foreground">{title}</p>
                {loading && value === undefined ? (
                  <Skeleton className="mt-1.5 h-8 w-16" />
                ) : (
                  <p className="mt-0.5 text-3xl font-semibold leading-tight tracking-tight text-foreground tabular-nums">
                    {typeof value === "number" ? value.toLocaleString() : "—"}
                  </p>
                )}
                <p className="mt-0.5 truncate text-xs text-muted-foreground">{subtitle}</p>
              </div>
              <ArrowUpRight className="size-5 shrink-0 text-muted-foreground/40 transition-colors group-hover:text-primary" />
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}
