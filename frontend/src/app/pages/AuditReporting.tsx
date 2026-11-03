import { useEffect, useState } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/card";
import { Button } from "../components/ui/button";
import { Badge } from "../components/ui/badge";
import { Input } from "../components/ui/input";
import {
  Table, TableBody, TableCell, TableHead, TableHeader, TableRow,
} from "../components/ui/table";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "../components/ui/select";
import { Download, Search, Loader2 } from "lucide-react";
import { auditService } from "../services/auditService";
import { DashboardStats, AuditLog } from "../types";
import { toast } from "sonner";

export default function AuditReporting() {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [logs, setLogs] = useState<AuditLog[]>([]);
  const [loading, setLoading] = useState(true);

  const [searchQuery, setSearchQuery] = useState("");
  const [actionFilter, setActionFilter] = useState("all");

  useEffect(() => {
    const load = async () => {
      setLoading(true);
      try {
        const [dashData, logsData] = await Promise.all([
          auditService.getDashboard(),
          auditService.getLogs({ limit: 100 }),
        ]);
        setStats(dashData);
        setLogs(logsData);
      } catch {
        // fallback silently
      } finally {
        setLoading(false);
      }
    };
    load();
  }, []);

  const filteredLogs = logs.filter((log) => {
    const q = searchQuery.trim().toLowerCase();
    const matchesSearch =
      !q ||
      String(log.FranchiseeId ?? "").includes(q) ||
      log.Action.toLowerCase().includes(q) ||
      (log.UserId ?? "").toLowerCase().includes(q) ||
      (log.UserName ?? "").toLowerCase().includes(q) ||
      (log.ProjectId ?? "").toLowerCase().includes(q) ||
      (log.EntityType ?? "").toLowerCase().includes(q) ||
      (log.Address ?? "").toLowerCase().includes(q) ||
      (log.BrandName ?? "").toLowerCase().includes(q);
    const matchesAction = actionFilter === "all" || log.Action === actionFilter;
    return matchesSearch && matchesAction;
  });

  const actions = Array.from(new Set(logs.map((l) => l.Action)));


  return (
    <div className="p-4 lg:p-8">
      <div className="w-full mx-auto">
        <div className="flex items-center justify-between mb-6 lg:mb-8">
          <div>
            <h1 className="text-2xl lg:text-3xl font-bold text-foreground mb-1">Audit & Reporting</h1>
            <p className="text-sm text-muted-foreground">System-wide import statistics and audit trail.</p>
          </div>
        </div>

        {/* Audit Log Table */}
        <Card className="border-border">
          <CardHeader>
            <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3">
              <CardTitle>Audit Log</CardTitle>
              <div className="flex gap-2">
                <div className="relative">
                  <Search className="absolute left-3 top-1/2 -translate-y-1/2 size-4 text-muted-foreground" />
                  <Input
                    placeholder="Search type, address, brand, user…"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    className="pl-9 w-52 h-9"
                  />
                </div>
                <Select value={actionFilter} onValueChange={setActionFilter}>
                  <SelectTrigger className="w-40 h-9">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">All Actions</SelectItem>
                    {actions.map((a) => (
                      <SelectItem key={a} value={a}>{a}</SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            </div>
          </CardHeader>
          <CardContent>
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow className="bg-muted/50">
                    <TableHead>Timestamp</TableHead>
                    <TableHead>Action</TableHead>
                    <TableHead>Type</TableHead>
                    <TableHead>Address</TableHead>
                    <TableHead>Batch</TableHead>
                    <TableHead>Franchisee</TableHead>
                    <TableHead>User</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {loading ? (
                    Array.from({ length: 5 }).map((_, i) => (
                      <TableRow key={i}>
                        {Array.from({ length: 7 }).map((_, j) => (
                          <TableCell key={j}><div className="h-4 bg-muted rounded animate-pulse" /></TableCell>
                        ))}
                      </TableRow>
                    ))
                  ) : filteredLogs.length > 0 ? (
                    filteredLogs.map((log) => (
                      <TableRow key={log.Id} className="hover:bg-muted/50">
                        <TableCell className="text-xs text-muted-foreground whitespace-nowrap">
                          {new Date(log.Timestamp).toLocaleString()}
                        </TableCell>
                        <TableCell>
                          <Badge className="capitalize text-xs">{log.Action}</Badge>
                        </TableCell>
                        <TableCell className="text-xs text-muted-foreground whitespace-nowrap">
                          {log.EntityType ?? "—"}
                        </TableCell>
                        <TableCell className="text-xs text-muted-foreground">
                          {log.Address ?? "—"}
                        </TableCell>
                        <TableCell className="text-xs font-mono text-muted-foreground whitespace-nowrap">
                          {log.ProjectId ?? "—"}
                        </TableCell>
                        <TableCell className="text-xs text-muted-foreground">
                          {log.FranchiseeId ?? "—"}
                        </TableCell>
                        <TableCell className="text-xs text-muted-foreground">
                          {log.UserId ?? "—"}
                        </TableCell>
                      </TableRow>
                    ))
                  ) : (
                    <TableRow>
                      <TableCell colSpan={7} className="text-center text-muted-foreground py-10">
                        No audit logs found.
                      </TableCell>
                    </TableRow>
                  )}
                </TableBody>
              </Table>
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
