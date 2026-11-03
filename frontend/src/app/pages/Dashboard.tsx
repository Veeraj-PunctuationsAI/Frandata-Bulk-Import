import { useEffect, useState } from "react";
import { auditService } from "../services/auditService";
import { importService } from "../services/importService";
import { DashboardStats, ProjectResponse } from "../types";
import { useAuthStore } from "../store/authStore";
import { useImportJobStore } from "../store/uiStore";
import StatsCards from "../components/dashboard/StatsCards";
import UploadSection from "../components/dashboard/UploadSection";
import { Input } from "../components/ui/input";

function todayStr() { return new Date().toISOString().slice(0, 10); }
function daysAgoStr(n: number) {
  const d = new Date(); d.setDate(d.getDate() - n); return d.toISOString().slice(0, 10);
}

export default function Dashboard() {
  const { hasPermission } = useAuthStore();
  const { setImportJob } = useImportJobStore();
  const lastJobCompletedAt = useImportJobStore((s) => s.lastJobCompletedAt);
  const canUpload = hasPermission("upload");

  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [dateFrom, setDateFrom] = useState(daysAgoStr(30));
  const [dateTo, setDateTo]     = useState(todayStr());

  const loadData = async (from = dateFrom, to = dateTo) => {
    setLoading(true);
    try {
      const [dashData] = await Promise.all([
        auditService.getDashboard({ date_from: from, date_to: to })
      ]);
      setStats(dashData);
    } catch {
      // silently fall back
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { loadData(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (lastJobCompletedAt) loadData(); }, [lastJobCompletedAt]); // eslint-disable-line react-hooks/exhaustive-deps

  const handleUploaded = (projectId: string, taskId: string | undefined, fileName: string) => {
    if (taskId) {
      setImportJob({ taskId, projectId, fileName, taskType: "import", status: "processing", progress: null });
    }
    loadData();
  };

  return (
    <div className="p-4 lg:p-8">
      <div className="w-full space-y-6 lg:space-y-8">

        {/* Header row: title left, date pickers right */}
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-2xl lg:text-3xl font-bold text-foreground mb-1">Dashboard</h1>
            <p className="text-sm text-muted-foreground">Overview of import activity and quick upload.</p>
          </div>
          <div className="flex items-end gap-3">
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground font-medium">From</label>
              <Input
                type="date"
                value={dateFrom}
                max={dateTo}
                className="h-8 w-36 text-sm"
                onChange={(e) => { setDateFrom(e.target.value); loadData(e.target.value, dateTo); }}
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground font-medium">To</label>
              <Input
                type="date"
                value={dateTo}
                min={dateFrom}
                max={todayStr()}
                className="h-8 w-36 text-sm"
                onChange={(e) => { setDateTo(e.target.value); loadData(dateFrom, e.target.value); }}
              />
            </div>
          </div>
        </div>

        <StatsCards stats={stats} loading={loading} />
        {canUpload && <UploadSection onUploaded={handleUploaded} />}
      </div>
    </div>
  );
}
