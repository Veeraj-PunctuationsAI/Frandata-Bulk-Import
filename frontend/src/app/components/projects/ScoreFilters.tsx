import { useEffect, useState } from "react";
import { ChevronsUpDown } from "lucide-react";
import { Button } from "../ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "../ui/popover";

/** The five stored match-score signals (keys match the backend's score_filters). */
export const SCORE_SIGNALS = [
  { key: "addr", label: "Address" },
  { key: "contact", label: "Contact Name" },
  { key: "company", label: "Unit Company" },
  { key: "contact_franchisee", label: "Contact → Franchisee" },
  { key: "company_franchisee", label: "Company → Franchisee" },
] as const;

export type ScoreSignal = (typeof SCORE_SIGNALS)[number]["key"];
export type ScoreOp = "gte" | "lte" | "gt" | "lt" | "eq";

export const SCORE_OPS: { value: ScoreOp; label: string }[] = [
  { value: "gte", label: "≥ (greater or equal)" },
  { value: "lte", label: "≤ (less or equal)" },
  { value: "gt", label: "> (greater than)" },
  { value: "lt", label: "< (less than)" },
  { value: "eq", label: "= (equal)" },
];

const OP_SYMBOL: Record<ScoreOp, string> = { gte: "≥", lte: "≤", gt: ">", lt: "<", eq: "=" };

export interface ScoreFilter {
  signal: ScoreSignal;
  op: ScoreOp;
  value: number;
}

/** "addr:gte:90,contact:lt:50" — the wire format for list params and apply bodies. */
export const encodeScoreFilters = (filters: ScoreFilter[]): string[] =>
  filters.map((f) => `${f.signal}:${f.op}:${f.value}`);

export const scoreFilterSummary = (f: ScoreFilter): string =>
  `${SCORE_SIGNALS.find((s) => s.key === f.signal)?.label ?? f.signal} ${OP_SYMBOL[f.op]} ${f.value}`;

type Row = { op: ScoreOp; text: string };
type Rows = Record<ScoreSignal, Row>;

const emptyRows = (): Rows =>
  Object.fromEntries(SCORE_SIGNALS.map((s) => [s.key, { op: "gte" as ScoreOp, text: "" }])) as Rows;

const rowsFromFilters = (filters: ScoreFilter[]): Rows => {
  const rows = emptyRows();
  filters.forEach((f) => { rows[f.signal] = { op: f.op, text: String(f.value) }; });
  return rows;
};

const parseValue = (text: string): number | null => {
  if (text.trim() === "") return null;
  const n = Number(text);
  return Number.isFinite(n) && n >= 0 && n <= 100 ? n : null;
};

const filtersFromRows = (rows: Rows): ScoreFilter[] =>
  SCORE_SIGNALS.flatMap((s) => {
    const v = parseValue(rows[s.key].text);
    return v === null ? [] : [{ signal: s.key, op: rows[s.key].op, value: v }];
  });

const keyOf = (filters: ScoreFilter[]) => encodeScoreFilters(filters).join(",");

/**
 * Five rows (one per signal): operator + custom 0–100 number. A row with an empty
 * or invalid number is simply not a filter. Controlled via `value`/`onChange`.
 */
export function ScoreFilterFields({
  value,
  onChange,
  compact = false,
}: {
  value: ScoreFilter[];
  onChange: (filters: ScoreFilter[]) => void;
  compact?: boolean;
}) {
  const [rows, setRows] = useState<Rows>(() => rowsFromFilters(value));

  // Re-sync only when the parent changes the value (e.g. dialog opens pre-filled
  // from the page filters, or Clear), not on our own emissions.
  useEffect(() => {
    if (keyOf(filtersFromRows(rows)) !== keyOf(value)) setRows(rowsFromFilters(value));
  }, [value]); // eslint-disable-line react-hooks/exhaustive-deps

  const update = (signal: ScoreSignal, patch: Partial<Row>) => {
    const next = { ...rows, [signal]: { ...rows[signal], ...patch } };
    setRows(next);
    onChange(filtersFromRows(next));
  };

  return (
    <div className="space-y-1.5">
      {SCORE_SIGNALS.map((s) => {
        const row = rows[s.key];
        const invalid = row.text.trim() !== "" && parseValue(row.text) === null;
        return (
          <div key={s.key} className="flex items-center gap-2">
            <span className={`text-xs text-slate-600 shrink-0 ${compact ? "w-36" : "w-40"}`}>{s.label}</span>
            <select
              value={row.op}
              onChange={(e) => update(s.key, { op: e.target.value as ScoreOp })}
              className="h-8 rounded-md border border-slate-200 bg-white px-1.5 text-xs cursor-pointer focus:outline-none focus:ring-1 focus:ring-violet-500"
              aria-label={`${s.label} operator`}
            >
              {SCORE_OPS.map((o) => (
                <option key={o.value} value={o.value}>{OP_SYMBOL[o.value]}</option>
              ))}
            </select>
            <input
              type="number"
              min={0}
              max={100}
              step="any"
              inputMode="decimal"
              placeholder="0–100"
              value={row.text}
              onChange={(e) => update(s.key, { text: e.target.value })}
              className={`h-8 w-20 rounded-md border bg-white px-2 text-xs focus:outline-none focus:ring-1 ${invalid ? "border-red-400 focus:ring-red-400" : "border-slate-200 focus:ring-violet-500"}`}
              aria-label={`${s.label} score`}
            />
          </div>
        );
      })}
    </div>
  );
}

/** Filter-bar pill: edits a draft, commits on Apply (avoids a request per keystroke). */
export function ScoreFilterPopover({
  value,
  onApply,
}: {
  value: ScoreFilter[];
  onApply: (filters: ScoreFilter[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<ScoreFilter[]>(value);

  useEffect(() => { if (open) setDraft(value); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  const label =
    value.length === 0 ? "All Scores" : value.length === 1 ? scoreFilterSummary(value[0]) : `${value.length} active`;

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          className="h-10 rounded-md border border-slate-200/80 bg-white px-4 py-1.5 text-sm shadow-[0_2px_8px_-3px_rgba(0,0,0,0.05)] hover:bg-slate-50/80 transition-all flex items-center gap-2 cursor-pointer focus:ring-1 focus:ring-violet-500 focus:border-violet-500 font-normal w-auto [&_svg]:size-3.5"
        >
          <span className="text-slate-500 font-semibold text-xs">Scores</span>
          <span className="bg-gray-100 text-gray-700 px-2 py-0.5 rounded-full text-[11px] font-bold tracking-wide max-w-[180px] truncate">
            {label}
          </span>
          <ChevronsUpDown className="size-3.5 shrink-0 opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-auto p-3 space-y-3 shadow-md border-slate-200/80" align="start">
        <div className="flex items-center justify-between border-b border-slate-100 pb-1.5">
          <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">Filter by Score</span>
          {(draft.length > 0 || value.length > 0) && (
            <button
              onClick={() => { setDraft([]); onApply([]); setOpen(false); }}
              className="text-[11px] font-medium text-slate-500 hover:text-slate-800 cursor-pointer"
            >
              Clear
            </button>
          )}
        </div>
        <ScoreFilterFields value={draft} onChange={setDraft} />
        <p className="text-[11px] text-slate-400 max-w-[18rem]">
          Scores are 0–100. Records with no stored score for a signal are excluded when that signal is filtered.
        </p>
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" className="h-8 text-xs" onClick={() => setOpen(false)}>Cancel</Button>
          <Button size="sm" className="h-8 text-xs" onClick={() => { onApply(draft); setOpen(false); }}>Apply</Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
