import {
  BarChart, Bar, PieChart, Pie, Cell,
  ResponsiveContainer, XAxis, YAxis, Tooltip, Legend, CartesianGrid,
} from "recharts";
import { Card, CardContent, CardHeader, CardTitle } from "../ui/card";
import { ReportData } from "../../types";
import { OUTCOME_LABEL } from "../../constants/records";

const PIE_COLORS = [
  "var(--color-chart-1)", "var(--color-chart-2)", "var(--color-chart-3)",
  "var(--color-chart-4)", "var(--color-chart-5)",
];

const MATCH_TYPE_LABELS: Record<string, string> = {
  exact_match:      "Exact Match",
  normalized_match: "Normalized",
  fuzzy_match:      "Fuzzy",
  ai_resolved:        "AI Resolved",
  need_review:        "Needs Review",
  new_record:        "New Record",
};

interface ReportChartsProps {
  report: ReportData | null;
}

function EmptyChart() {
  return (
    <div className="h-[220px] flex items-center justify-center text-muted-foreground text-sm">
      No data available
    </div>
  );
}

function WrappedXTick({ x, y, payload }: { x?: number; y?: number; payload?: { value: string } }) {
  const words = (payload?.value ?? "").split(" ");
  const lines: string[] = [];
  let current = "";
  for (const word of words) {
    const candidate = current ? `${current} ${word}` : word;
    if (candidate.length > 14 && current) { lines.push(current); current = word; }
    else { current = candidate; }
  }
  if (current) lines.push(current);

  return (
    <g transform={`translate(${x},${y})`}>
      {lines.map((line, i) => (
        <text key={i} x={0} y={0} dy={4 + i * 12}
          textAnchor="middle" fontSize={10} fill="currentColor">
          {line}
        </text>
      ))}
    </g>
  );
}

export default function ReportCharts({ report }: ReportChartsProps) {
  if (!report) return null;

  const matchTypePie = report.MatchTypeBreakdown.map((r) => ({
    name:  MATCH_TYPE_LABELS[r.MatchType] ?? r.MatchType,
    value: r.Count,
  }));
  const pieTotal = matchTypePie.reduce((s, r) => s + r.value, 0);

  const outcomeBars = report.OutcomeBreakdown.map((r) => ({
    name:  OUTCOME_LABEL[r.Outcome]?.label ?? r.Outcome,
    count: r.Count,
  }));

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">

      {/* 1 — Match type pie */}
      <div className="rounded-xl border border-border bg-white dark:bg-background shadow-sm p-6">
        <h3 className="text-base font-bold text-foreground mb-4">Match Type Breakdown</h3>
        <div>
          {matchTypePie.length > 0 ? (
            <ResponsiveContainer width="100%" height={260}>
              <PieChart>
                <Pie
                  data={matchTypePie} dataKey="value" nameKey="name"
                  cx="50%" cy="50%" outerRadius={95} paddingAngle={0}
                >
                  {matchTypePie.map((_, i) => <Cell key={i} fill={PIE_COLORS[i % PIE_COLORS.length]} />)}
                </Pie>
                <Tooltip
                  formatter={(value: number, name: string) => {
                    const pct = pieTotal > 0 ? (value / pieTotal) * 100 : 0;
                    const pctStr = pct < 0.1 ? pct.toFixed(3) : pct.toFixed(1);
                    return [`${pctStr}% (${value.toLocaleString()})`, name];
                  }}
                />
                <Legend iconSize={10} />
              </PieChart>
            </ResponsiveContainer>
          ) : <EmptyChart />}
        </div>
      </div>

      {/* 2 — Outcome distribution (vertical bars) */}
      <div className="rounded-xl border border-border bg-white dark:bg-background shadow-sm p-6">
        <h3 className="text-base font-bold text-foreground mb-4">Outcome Distribution</h3>
        <div>
          {outcomeBars.length > 0 ? (
            <ResponsiveContainer width="100%" height={280}>
              <BarChart data={outcomeBars} margin={{ top: 4, right: 8, bottom: 50, left: 0 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} />
                <XAxis
                  dataKey="name" interval={0}
                  tick={<WrappedXTick />} height={55}
                />
                <YAxis tick={{ fontSize: 11 }} allowDecimals={false} />
                <Tooltip />
                <Bar dataKey="count" fill="var(--primary)" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : <EmptyChart />}
        </div>
      </div>

    </div>
  );
}
