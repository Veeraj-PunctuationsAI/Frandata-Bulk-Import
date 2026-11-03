import {
  Table, TableBody, TableCell, TableHead, TableHeader, TableRow,
} from "../ui/table";
import { Popover, PopoverContent, PopoverTrigger } from "../ui/popover";
import { MatchDetail, RecordResponse } from "../../types";
import { MatchTypeBadge, ReviewStatusBadge, OutcomeBadge } from "../shared/StatusBadge";
import { Info } from "lucide-react";

export interface RecordsTableProps {
  records: RecordResponse[];
  loading: boolean;
}

function buildAddress(d: Record<string, any> | null | undefined): string {
  if (!d) return "";
  const parts = [
    d.Address1,
    d.Address2,
    d.City,
    d.State && d.Zip ? `${d.State} ${d.Zip}` : d.State ?? d.Zip,
  ].filter(Boolean);
  return parts.join(", ");
}

function Cell({ value, isDiff, isDb }: {
  value: string | null | undefined;
  isDiff?: boolean;
  isDb?: boolean;
}) {
  const base = "text-xs px-3 py-1";
  if (!value) return <TableCell className={`${base} ${isDb ? "text-muted-foreground" : "text-muted-foreground"}`}>—</TableCell>;
  return (
    <TableCell className={`${base} ${isDiff ? "text-amber-700 font-semibold" : isDb ? "text-muted-foreground" : "text-foreground"}`}>
      {value}
    </TableCell>
  );
}

function DecisionPopover({ detail, aiReasoning, reviewStatus, rejectionReason }: {
  detail: MatchDetail | null | undefined;
  aiReasoning?: any[] | null;
  reviewStatus: string;
  rejectionReason?: string | null;
}) {
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button className="inline-flex items-center gap-1 hover:opacity-80 transition-opacity">
          <ReviewStatusBadge status={reviewStatus as any} />
          <Info className="size-3 text-muted-foreground" />
        </button>
      </PopoverTrigger>
      <PopoverContent side="left" align="start" className="w-72 p-4 space-y-3">
        {detail ? (
          <>
            {!aiReasoning || aiReasoning.length === 0 ? (
              <div>
                <p className="text-[11px] font-bold uppercase tracking-wide text-muted-foreground mb-0.5">Rule</p>
                <p className="text-sm font-semibold text-foreground leading-tight">{detail.rule_name}</p>
                <p className="text-[11px] text-muted-foreground font-mono mt-0.5">
                  {detail.rule_slug} · {detail.match_pass}
                </p>
              </div>
            ) : (
              <div>
                <p className="text-[11px] font-bold uppercase tracking-wide text-muted-foreground mb-0.5">Rule Slug / Pass</p>
                <p className="text-[11px] text-muted-foreground font-mono">
                  {detail.rule_slug} · {detail.match_pass}
                </p>
              </div>
            )}
            {detail.scores && Object.keys(detail.scores).length > 0 && (
              <div>
                <p className="text-[11px] font-bold uppercase tracking-wide text-muted-foreground mb-1">Scores</p>
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(detail.scores).map(([k, v]) => (
                    <span key={k} className={`text-xs px-2 py-0.5 rounded-full font-medium ${
                      v >= 90 ? "bg-green-100 text-green-700"
                      : v >= 70 ? "bg-yellow-100 text-yellow-700"
                      : "bg-red-100 text-red-700"
                    }`}>
                      {k.charAt(0).toUpperCase() + k.slice(1)} {Math.round(v)}%
                    </span>
                  ))}
                </div>
              </div>
            )}
            {detail.actions && detail.actions.length > 0 && (
              <div>
                <p className="text-[11px] font-bold uppercase tracking-wide text-muted-foreground mb-1">Actions</p>
                <ul className="space-y-0.5">
                  {detail.actions.map((a, i) => (
                    <li key={i} className="text-xs text-muted-foreground flex items-start gap-1.5">
                      <span className="mt-1 size-1.5 rounded-full bg-slate-400 shrink-0" />
                      {a}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </>
        ) : (
          <p className="text-xs text-muted-foreground italic">No decision detail available.</p>
        )}
        {aiReasoning && aiReasoning.length > 0 && (
          <div className="border-t border-border pt-2">
            <p className="text-[11px] font-bold uppercase tracking-wide text-blue-400 mb-1">Reasoning</p>
            <p className="text-xs text-blue-700 italic leading-snug" style={{ whiteSpace: "pre-wrap" }}>
              {typeof aiReasoning[0] === "string"
                ? aiReasoning[0].split("**").map((part, idx) => idx % 2 === 1 ? <strong key={idx} className="font-bold">{part}</strong> : part)
                : JSON.stringify(aiReasoning[0])}
            </p>
          </div>
        )}
        {rejectionReason && (
          <div className="border-t border-border pt-2">
            <p className="text-[11px] font-bold uppercase tracking-wide text-red-400 mb-0.5">Rejection Reason</p>
            <p className="text-xs text-red-600">{rejectionReason}</p>
          </div>
        )}
      </PopoverContent>
    </Popover>
  );
}

function RecordGroup({ record }: { record: RecordResponse }) {
  const inc = record.IncomingData || {};
  const db  = record.ExistingData?.[0] || {};

  const incAddr = buildAddress(inc);
  const dbAddr  = buildAddress(db);

  const differs = (a: any, b: any) =>
    record.ExistingData?.[0] != null && String(a ?? "").trim() !== String(b ?? "").trim();

  // Unified helpers to extract ContactName and BrandName fields dynamically or from top level
  const getContactName = (d: any) => {
    if (d.ContactName) return d.ContactName;
    if (d.Contacts && Array.isArray(d.Contacts) && d.Contacts[0]) {
      return d.Contacts[0].contact_name || d.Contacts[0].ContactName || "";
    }
    return d.Name || "";
  };

  const getBrandName = (d: any) => d.BrandName || "";
  const getCompanyName = (d: any) => d.UnitCompanyName || d.CompanyName || "";

  const incBrand = getBrandName(inc);
  const dbBrand = getBrandName(db);
  const incCompany = getCompanyName(inc);
  const dbCompany = getCompanyName(db);
  const incContact = getContactName(inc);
  const dbContact = getContactName(db);

  return (
    <>
      <TableRow className="border-t border-border">
        <Cell value={incBrand} />
        <Cell value={incAddr || inc.Address1} />
        <Cell value={incCompany} />
        <Cell value={incContact} />
        <TableCell rowSpan={2} className="align-middle px-3 border-l border-border whitespace-nowrap">
          <MatchTypeBadge type={record.MatchType} />
        </TableCell>
        <TableCell rowSpan={2} className="align-middle px-3 text-xs text-muted-foreground whitespace-nowrap">
          {record.MatchedFranchiseeId ?? <span className="text-muted-foreground">—</span>}
        </TableCell>
        <TableCell rowSpan={2} className="align-middle px-3 whitespace-nowrap">
          <OutcomeBadge outcome={record.Outcome} />
        </TableCell>
        <TableCell rowSpan={2} className="align-middle px-3">
          <DecisionPopover
            detail={record.MatchDetail}
            aiReasoning={record.AiReasoning}
            reviewStatus={record.ReviewStatus}
            rejectionReason={record.RejectionReason}
          />
        </TableCell>
      </TableRow>
      <TableRow className="bg-muted/50 border-b border-border">
        <Cell value={dbBrand} isDiff={differs(incBrand, dbBrand)} isDb />
        <Cell value={dbAddr || db.Address1} isDiff={differs(incAddr || inc.Address1, dbAddr || db.Address1)} isDb />
        <Cell value={dbCompany} isDiff={differs(incCompany, dbCompany)} isDb />
        <Cell value={dbContact} isDiff={differs(incContact, dbContact)} isDb />
      </TableRow>
    </>
  );
}

export default function RecordsTable({ records, loading }: RecordsTableProps) {
  return (
    <div className="overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow className="bg-muted/50">
            <TableHead className="text-xs px-3 py-2">Brand</TableHead>
            <TableHead className="text-xs px-3 py-2">Address</TableHead>
            <TableHead className="text-xs px-3 py-2">Company</TableHead>
            <TableHead className="text-xs px-3 py-2">Contact</TableHead>
            <TableHead className="text-xs px-3 py-2 border-l border-border">Method</TableHead>
            <TableHead className="text-xs px-3 py-2">Matched FID</TableHead>
            <TableHead className="text-xs px-3 py-2">Outcome</TableHead>
            <TableHead className="text-xs px-3 py-2">Decision</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {loading ? (
            Array.from({ length: 6 }).map((_, i) => (
              <>
                <TableRow key={`sk-a-${i}`} className="border-t border-border">
                  {Array.from({ length: 8 }).map((_, j) => (
                    <TableCell key={j} className="px-3 py-1">
                      <div className="h-3 bg-muted rounded animate-pulse w-20 bg-muted" />
                    </TableCell>
                  ))}
                </TableRow>
                <TableRow key={`sk-b-${i}`} className="bg-muted/50 border-b border-border">
                  {Array.from({ length: 4 }).map((_, j) => (
                    <TableCell key={j} className="px-3 py-1">
                      <div className="h-3 bg-muted rounded animate-pulse w-16" />
                    </TableCell>
                  ))}
                </TableRow>
              </>
            ))
          ) : records.length > 0 ? (
            records.map((r) => <RecordGroup key={r.Id} record={r} />)
          ) : (
            <TableRow>
              <TableCell colSpan={8} className="text-center text-muted-foreground py-10">
                No records found.
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>
    </div>
  );
}
