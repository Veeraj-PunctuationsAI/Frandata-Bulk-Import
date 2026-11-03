import { useState, useEffect, useCallback } from "react";
import { createPortal } from "react-dom";
import { usePopper } from "react-popper";
import type { CustomCellRendererProps } from "ag-grid-react";
import { ExternalLink, Info, Trash, Trash2 } from "lucide-react";
import { RecordResponse } from "../../types";
import { MATCH_FILTER_OPTIONS, OUTCOME_LABEL, REVIEW_OPTIONS, STATUS_COLOR, OUTCOMES, FILE_TYPES } from "../../constants/records";

export { REVIEW_OPTIONS, STATUS_COLOR };

export function resolveFrontendOutcome(
    outcome: string | null | undefined,
    matchedFranchiseeId: number | null | undefined,
): string {
    if (outcome === OUTCOMES.existing_unit_new_franchisee) {
        return matchedFranchiseeId != null
            ? OUTCOMES.existing_unit_transfer_franchisee
            : OUTCOMES.existing_unit_new_franchisee;
    }
    return outcome ?? "";
}

// ─── Types ────────────────────────────────────────────────────────────────────

export interface RowData extends Record<string, unknown> {
    _key: string;
    _id: number;
    _rowNum: number;
    _isIncoming: boolean;
    _isDbOnly: boolean;
    _reviewStatus: string;
    _outcome: string;
    _dirty: boolean;
    _matchSummary: string;
    _candidateCount: number;
    _dbIndex: number;
    _selectUnit?: boolean;
    _selectFranchisee?: boolean;
    _hasUnitId?: boolean;
    _candidateId?: number;
    _rejectionReason?: string | null;
    _isXbrand?: boolean;
    _xbrandBrands?: string;
    // Matching scores (only set on incoming rows; null = no score available)
    _scoreAddr?: number | null;
    _scoreContact?: number | null;
    _scoreCompany?: number | null;
    _scoreContactFranchisee?: number | null;
    _scoreCompanyFranchisee?: number | null;
    _scoreSources?: Record<string, { candidate_index?: number; unit_id?: number; franchisee_id?: number; score?: number }>;
    _candidateScores?: Array<{ candidate_index: number; unit_id?: number; franchisee_id?: number; scores: Record<string, number> }>;
}

// ─── Score column helpers ──────────────────────────────────────────────────────

export const SCORE_LABEL_MAP: Record<string, string> = {
    addr: "Addr",
    contact: "Contact",
    unit_company: "Unit Co.",
    franchisee_company: "Fr. Co.",
    contact_franchisee: "Ct→Fr",
    company_franchisee: "Co→Fr",
};

/** Score cell — shows a compact score value without background colors or hover popovers. */
export function ScoreCell({ value, data }: { value: number | null | undefined; data?: RowData }) {
    if (value == null || value === undefined) {
        if (!data?._isIncoming && !data?._isDbOnly) return null;
        return <span style={{ color: "var(--muted-foreground)", fontSize: 10 }}>—</span>;
    }
    const n = Math.round(value as number);
    return (
        <span
            style={{
                display: "inline-block",
                minWidth: 32,
                textAlign: "center",
                fontSize: 11,
                fontWeight: 500,
                color: "var(--foreground)",
            }}
        >
            {n}
        </span>
    );
}

// ─── Cell Renderers ───────────────────────────────────────────────────────────

export function FranchiseeIdCell({ value }: { value: any; data: RowData }) {
    if (!value) return null;
    return (
        <div style={{ display: "flex", alignItems: "center", gap: 5 }}>
            <span>{String(value)}</span>
            <a
                href={`https://franchisee.frandata.com/Franchisee/Detail?fId=${value}`}
                target="_blank"
                rel="noopener noreferrer"
                onClick={(e) => e.stopPropagation()}
                style={{ color: "var(--muted-foreground)", lineHeight: 0, flexShrink: 0 }}
                title="Open in FranData"
            >
                <ExternalLink size={11} />
            </a>
        </div>
    );
}

export function OutcomeCell({ value, data }: { value: string; data: RowData }) {
    if (!value || (!data?._isIncoming && !data?._isDbOnly)) return null;
    const cfg = OUTCOME_LABEL[value];
    if (!cfg) return <span style={{ fontSize: 11, color: "#94a3b8" }}>{value === 'db_only' ? 'DB Only' : value}</span>;
    return (
        <span style={{ fontSize: 11, fontWeight: 600, color: cfg.color }}>{cfg.label}</span>
    );
}

// Module-level: only one popover open at a time
let _closeActivePopover: (() => void) | null = null;

export function closeMatchInfoPopover() {
    if (_closeActivePopover) _closeActivePopover();
}

export function MatchInfoCell({ value, data }: { value: string; data?: RowData }) {
    const [open, setOpen] = useState(false);
    const [refEl, setRefEl] = useState<HTMLButtonElement | null>(null);
    const [popEl, setPopEl] = useState<HTMLDivElement | null>(null);

    const openPopover = useCallback(() => {
        if (_closeActivePopover) _closeActivePopover();
        setOpen(true);
        _closeActivePopover = () => setOpen(false);
    }, []);

    const closePopover = useCallback(() => {
        setOpen(false);
        _closeActivePopover = null;
    }, []);

    const { styles, attributes } = usePopper(refEl, popEl, {
        placement: "left",
        modifiers: [
            { name: "offset", options: { offset: [0, 8] } },
            { name: "preventOverflow", options: { padding: 8 } },
            { name: "flip", options: { fallbackPlacements: ["right", "top", "bottom"] } },
        ],
    });

    useEffect(() => {
        if (!open) return;
        const handleClick = (e: MouseEvent) => {
            if (!refEl?.contains(e.target as Node) && !popEl?.contains(e.target as Node)) {
                closePopover();
            }
        };
        const handleKeyDown = (e: KeyboardEvent) => {
            if (e.key === "Escape") {
                e.preventDefault();
                e.stopPropagation();
                closePopover();
            }
        };
        document.addEventListener("mousedown", handleClick);
        document.addEventListener("keydown", handleKeyDown, true);
        return () => {
            document.removeEventListener("mousedown", handleClick);
            document.removeEventListener("keydown", handleKeyDown, true);
        };
    }, [open, refEl, popEl, closePopover]);

    useEffect(() => {
        if (!refEl) return;
        const cellEl = refEl.closest(".ag-cell");
        if (!cellEl) return;
        const handleCellKeyDown = (e: Event) => {
            const ke = e as KeyboardEvent;
            if (ke.key === "Enter") {
                ke.preventDefault();
                ke.stopPropagation();
                open ? closePopover() : openPopover();
            }
        };
        cellEl.addEventListener("keydown", handleCellKeyDown);
        return () => cellEl.removeEventListener("keydown", handleCellKeyDown);
    }, [refEl, open, openPopover, closePopover]);

    const parts = (value ?? "").split("||");
    const [outcome, matchType, rule, scoresRaw, aiReason, rawPreAiOutcome, rawPostAiOutcome, rawPreAiRule] = parts;
    const scores = scoresRaw ? scoresRaw.split(";").filter(Boolean) : [];

    const matchedFid = data?._matchedFranchiseeId;
    const preAiOutcome = resolveFrontendOutcome(rawPreAiOutcome, matchedFid);
    const postAiOutcome = resolveFrontendOutcome(rawPostAiOutcome || outcome, matchedFid);
    const preAiRule = rawPreAiRule || rule;
    const isAiResolved = matchType === "ai_resolved" || !!aiReason;

    const hasContent =
        (outcome && outcome !== "") ||
        (matchType && matchType !== "") ||
        scores.length > 0 ||
        rule ||
        (aiReason && aiReason !== "") ||
        (data && data._reviewStatus === "rejected" && !!data._rejectionReason);

    if (!hasContent) return null;

    return (
        <>
            <button
                type="button"
                className="cursor-pointer focus:outline-none focus:ring-1 focus:ring-violet-500 rounded p-0.5"
                ref={setRefEl}
                onMouseDown={(e) => e.stopPropagation()}
                onClick={(e) => { e.stopPropagation(); open ? closePopover() : openPopover(); }}
                onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        e.stopPropagation();
                        open ? closePopover() : openPopover();
                    } else if (e.key === "Escape" && open) {
                        e.preventDefault();
                        e.stopPropagation();
                        closePopover();
                    }
                }}
                title="View match info (Enter to open, Esc to close)"
                tabIndex={0}
            >
                <Info size={11} strokeWidth={2.5} />
            </button>

            {open && createPortal(
                <div
                    ref={setPopEl}
                    style={{
                        ...styles.popper,
                        background: "var(--card)",
                        border: "1px solid var(--border)",
                        borderRadius: 10,
                        boxShadow: "0 8px 28px rgba(0,0,0,0.13)",
                        padding: "12px 14px",
                        minWidth: 220,
                        maxWidth: 300,
                        zIndex: 99999,
                    }}
                    {...attributes.popper}
                >
                    <div style={{ fontSize: 11, color: "var(--foreground)", display: "flex", flexDirection: "column", gap: 8 }}>
                        {isAiResolved ? (
                            <>
                                {outcome && outcome !== "" && (
                                    <div>
                                        <div style={{ color: "var(--muted-foreground)", fontSize: 9, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 2 }}>Current Outcome</div>
                                        <div style={{ fontWeight: 700, color: "var(--primary)", fontSize: 11 }}>
                                            {OUTCOME_LABEL[outcome]?.label ?? outcome.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase())}
                                        </div>
                                    </div>
                                )}
                                {preAiOutcome && preAiOutcome !== "" && (
                                    <div>
                                        <div style={{ color: "var(--muted-foreground)", fontSize: 9, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 2 }}>Pre-AI Outcome</div>
                                        <div style={{ fontWeight: 600, color: "var(--muted-foreground)", fontSize: 10 }}>
                                            {OUTCOME_LABEL[preAiOutcome]?.label ?? preAiOutcome.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase())}
                                            {preAiRule && preAiRule !== "" && (
                                                <div style={{ fontSize: 9, color: "var(--muted-foreground)", fontStyle: "italic", marginTop: 1 }}>
                                                    Rule: {preAiRule}
                                                </div>
                                            )}
                                        </div>
                                    </div>
                                )}
                                {postAiOutcome && postAiOutcome !== "" && (
                                    <div>
                                        <div style={{ color: "var(--muted-foreground)", fontSize: 9, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 2 }}>Post-AI Outcome</div>
                                        <div style={{ fontWeight: 600, color: "var(--muted-foreground)", fontSize: 10 }}>
                                            {OUTCOME_LABEL[postAiOutcome]?.label ?? postAiOutcome.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase())}
                                        </div>
                                    </div>
                                )}
                            </>
                        ) : (
                            <>
                                {outcome && outcome !== "" && (
                                    <div>
                                        <div style={{ color: "var(--muted-foreground)", fontSize: 9, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 2 }}>Current Outcome</div>
                                        <div style={{ fontWeight: 700, color: "var(--primary)", fontSize: 11 }}>
                                            {OUTCOME_LABEL[outcome]?.label ?? outcome.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase())}
                                        </div>
                                    </div>
                                )}
                            </>
                        )}
                        {matchType && matchType !== "" && (
                            <div>
                                <div style={{ color: "var(--muted-foreground)", fontSize: 9, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 2 }}>Match Type</div>
                                <div style={{ fontWeight: 600, fontSize: 11 }}>
                                    {MATCH_FILTER_OPTIONS.find((o) => o.value === matchType)?.label ?? matchType.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase())}
                                </div>
                            </div>
                        )}
                        {scores.length > 0 && (
                            <div>
                                <div style={{ color: "var(--muted-foreground)", fontSize: 9, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 4 }}>
                                    Scores & Candidate Sources
                                </div>
                                <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                                    {scores.map((s) => {
                                        const [k, v] = s.split(":");
                                        const num = Number(v);
                                        const SCORE_LABEL_MAP: Record<string, string> = {
                                            addr: "Address",
                                            unit_company: "Unit Company",
                                            franchisee_company: "Franchisee Company",
                                            contact: "Contact Name",
                                            contact_franchisee: "Contact to Franchisee",
                                        };
                                        const label = SCORE_LABEL_MAP[k] ?? k.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase());
                                        const src = data?._scoreSources?.[k];
                                        const srcText = src && src.candidate_index != null
                                            ? ` (Cand #${src.candidate_index + 1}${src.franchisee_id ? ` FID:${src.franchisee_id}` : ""})`
                                            : "";
                                        return (
                                            <div key={k} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 10 }}>
                                                <span style={{ color: "var(--muted-foreground)", fontWeight: 500 }}>
                                                    {label}
                                                    <span style={{ color: "var(--foreground)", fontWeight: 600, fontSize: 9 }}>{srcText}</span>:
                                                </span>
                                                <span
                                                    style={{
                                                        fontSize: 10, padding: "1px 6px", borderRadius: 4, fontWeight: 600,
                                                        background: "var(--muted)",
                                                        color: "var(--muted-foreground)",
                                                    }}
                                                >
                                                    {Math.round(num)}%
                                                </span>
                                            </div>
                                        );
                                    })}
                                </div>
                            </div>
                        )}
                        {rule && !aiReason && (
                            <div>
                                <div style={{ color: "var(--muted-foreground)", fontSize: 9, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 2 }}>Rule</div>
                                <div style={{ fontStyle: "italic", color: "var(--muted-foreground)", fontSize: 10 }}>{rule}</div>
                            </div>
                        )}
                        {aiReason && aiReason !== "" && (
                            <div>
                                <div style={{ color: "var(--muted-foreground)", fontSize: 9, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 2 }}>Reasoning</div>
                                <div style={{ fontStyle: "italic", color: "var(--muted-foreground)", fontSize: 10, whiteSpace: "pre-wrap" }}>
                                    {(aiReason ?? "").split("**").map((part, idx) => idx % 2 === 1 ? <strong key={idx}>{part}</strong> : part)}
                                </div>
                            </div>
                        )}            {data?._isXbrand && (
                            <div>
                                <div style={{ color: "var(--muted-foreground)", fontSize: 9, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 2 }}>Found in Other Brand</div>
                                <div style={{ fontSize: 11, fontWeight: 700, color: "#d97706" }}>
                                    {data._xbrandBrands || "—"}
                                </div>
                            </div>
                        )}            {data && data._reviewStatus === "rejected" && data._rejectionReason && (
                            <div>
                                <div style={{ color: "var(--muted-foreground)", fontSize: 9, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.06em", marginBottom: 2 }}>Rejection Reason</div>
                                <div style={{ fontSize: 11, color: "var(--destructive)", whiteSpace: "pre-wrap" }}>{data._rejectionReason}</div>
                            </div>
                        )}
                    </div>
                </div>,
                document.body,
            )}
        </>
    );
}

function isCandidateSelected(
    fileType: string | undefined,
    outcome: string,
    recordId: number,
    dbIndex: number,
    selectedUnitMap: Map<number, number> | undefined,
    selectedFranchiseeMap: Map<number, number> | undefined,
    candidateCount: number
): boolean {
    if (outcome === OUTCOMES.db_only) {
        return false;
    }
    if (fileType === FILE_TYPES.unit_address) {
        if (candidateCount > 1) {
            if (outcome === OUTCOMES.existing_unit_existing_franchisee || outcome === OUTCOMES.existing_unit_transfer_franchisee) {
                const unitIdx = selectedUnitMap?.has(recordId) ? selectedUnitMap.get(recordId) : 0;
                const franIdx = selectedFranchiseeMap?.has(recordId) ? selectedFranchiseeMap.get(recordId) : 0;
                return unitIdx === dbIndex || franIdx === dbIndex;
            }
            if (outcome === OUTCOMES.existing_unit_new_franchisee) {
                const unitIdx = selectedUnitMap?.has(recordId) ? selectedUnitMap.get(recordId) : 0;
                return unitIdx === dbIndex;
            }
            if (outcome === OUTCOMES.new_unit_existing_franchisee) {
                const franIdx = selectedFranchiseeMap?.has(recordId) ? selectedFranchiseeMap.get(recordId) : 0;
                return franIdx === dbIndex;
            }
            return false;
        }
        return outcome !== OUTCOMES.new_unit_new_franchisee && outcome !== OUTCOMES.review;
    }
    if (fileType === FILE_TYPES.hq_address) {
        return outcome === OUTCOMES.hq_existing_address;
    }
    if (fileType === FILE_TYPES.partial_update) {
        return [
            OUTCOMES.updated_phone,
            OUTCOMES.updated_contact,
            OUTCOMES.existing_contact_updated
        ].includes(outcome as any);
    }
    return false;
}

export function CandidateUnitRadioCell({ data, context }: CustomCellRendererProps<RowData>) {
    if (!data || data._isIncoming || data._isDbOnly) return null;
    if ((data._candidateCount ?? 1) <= 1) return null;

    const overrideOutcome = context?.outcomeOverrideRef?.current?.get(data._id);
    const baseRecord = (context?.records as RecordResponse[])?.find((r: RecordResponse) => r.Id === data._id);
    const baseOutcome = baseRecord?.Outcome ?? "";
    const currentOutcome = overrideOutcome ?? baseOutcome;
    const isApplied = (baseRecord?.ReviewStatus ?? "") === "applied";

    const candidateId = data._candidateId;
    const isDeleted = candidateId != null && !!context?.deletedCandidatesMap?.get(data._id)?.has(candidateId);
    const isSelected =
        currentOutcome !== OUTCOMES.new_unit_new_franchisee &&
        currentOutcome !== OUTCOMES.new_unit_existing_franchisee &&
        (context?.selectedUnitMap?.get(data._id) ?? -1) === data._dbIndex;

    const hasNoUnitId = !data._hasUnitId;
    const isDisabled = isApplied || isDeleted || currentOutcome === OUTCOMES.new_unit_new_franchisee || currentOutcome === OUTCOMES.new_unit_existing_franchisee || hasNoUnitId || !!context?.saving || !!context?.applyingSelected || !!context?.loading;

    const title = isApplied
        ? "Locked — record is applied"
        : isDeleted
            ? "Disabled — candidate is marked for deletion"
            : hasNoUnitId
                ? "Disabled — candidate franchisee has no unit record"
                : isDisabled
                    ? "Disabled while saving or processing"
                    : "Select as existing unit";

    return (
        <div style={{ display: "flex", alignItems: "center", justifyContent: "center", height: "100%" }}>
            <button
                onClick={() => !isDisabled && context?.onSelectUnit?.(data._id, data._dbIndex ?? 0)}
                disabled={isDisabled}
                title={title}
                className="transition-all active:scale-90"
                style={{
                    height: 18,
                    width: 18,
                    borderRadius: "50%",
                    border: isSelected
                        ? "2px solid var(--hl-select-unit)"
                        : "2px solid #cbd5e1",
                    display: "inline-flex",
                    alignItems: "center",
                    justifyContent: "center",
                    cursor: isDisabled ? "not-allowed" : "pointer",
                    opacity: isDisabled ? 0.4 : 1,
                    backgroundColor: isSelected ? "var(--hl-select-unit-bg)" : "transparent",
                    boxShadow: isSelected ? "0 0 0 3px color-mix(in srgb, var(--hl-select-unit) 25%, transparent)" : "none",
                    outline: "none",
                    padding: 0,
                    boxSizing: "border-box",
                    lineHeight: 0,
                }}
            >
                {isSelected && (
                    <div
                        style={{
                            height: 8,
                            width: 8,
                            borderRadius: "50%",
                            backgroundColor: "var(--hl-select-unit)",
                            flexShrink: 0,
                        }}
                    />
                )}
            </button>
        </div>
    );
}

export function CandidateFranchiseeRadioCell({ data, context }: CustomCellRendererProps<RowData>) {
    if (!data || data._isIncoming || data._isDbOnly) return null;
    if ((data._candidateCount ?? 1) <= 1) return null;

    const overrideOutcome = context?.outcomeOverrideRef?.current?.get(data._id);
    const baseRecord = (context?.records as RecordResponse[])?.find((r: RecordResponse) => r.Id === data._id);
    const baseOutcome = resolveFrontendOutcome(baseRecord?.Outcome, baseRecord?.MatchedFranchiseeId);
    const currentOutcome = overrideOutcome ?? baseOutcome;
    const isApplied = (baseRecord?.ReviewStatus ?? "") === "applied";

    const candidateId = data._candidateId;
    const isDeleted = candidateId != null && !!context?.deletedCandidatesMap?.get(data._id)?.has(candidateId);
    const isSelected =
        currentOutcome !== OUTCOMES.new_unit_new_franchisee &&
        currentOutcome !== OUTCOMES.existing_unit_new_franchisee &&
        (context?.selectedFranchiseeMap?.get(data._id) ?? -1) === data._dbIndex;

    // Disable franchisee selection for "new franchisee" outcome (no transfer); enable for transfer outcome
    const isDisabled = isApplied || isDeleted ||
        currentOutcome === OUTCOMES.new_unit_new_franchisee ||
        currentOutcome === OUTCOMES.existing_unit_new_franchisee ||
        !!context?.saving || !!context?.applyingSelected || !!context?.loading;

    const title = isApplied
        ? "Locked — record is applied"
        : isDeleted
            ? "Disabled — candidate is marked for deletion"
            : currentOutcome === OUTCOMES.existing_unit_new_franchisee
                ? "Disabled — outcome is New Franchisee (not a transfer); change outcome to Transfer Franchisee to select"
                : isDisabled
                    ? "Disabled while saving or processing"
                    : "Select as matching/transfer franchisee";

    return (
        <div style={{ display: "flex", alignItems: "center", justifyContent: "center", height: "100%" }}>
            <button
                onClick={() => !isDisabled && context?.onSelectFranchisee?.(data._id, data._dbIndex ?? 0)}
                disabled={isDisabled}
                title={title}
                className="transition-all active:scale-90"
                style={{
                    height: 18,
                    width: 18,
                    borderRadius: "50%",
                    border: isSelected
                        ? "2px solid var(--hl-select-fran)"
                        : "2px solid #cbd5e1",
                    display: "inline-flex",
                    alignItems: "center",
                    justifyContent: "center",
                    cursor: isDisabled ? "not-allowed" : "pointer",
                    opacity: isDisabled ? 0.4 : 1,
                    backgroundColor: isSelected ? "var(--hl-select-fran-bg)" : "transparent",
                    boxShadow: isSelected ? "0 0 0 3px color-mix(in srgb, var(--hl-select-fran) 25%, transparent)" : "none",
                    outline: "none",
                    padding: 0,
                    boxSizing: "border-box",
                    lineHeight: 0,
                }}
            >
                {isSelected && (
                    <div
                        style={{
                            height: 8,
                            width: 8,
                            borderRadius: "50%",
                            backgroundColor: "var(--hl-select-fran)",
                            flexShrink: 0,
                        }}
                    />
                )}
            </button>
        </div>
    );
}


export function StatusCell({ value, data }: { value: string; data: RowData }) {
    if (!data?._isIncoming || !value) return null;
    const color = STATUS_COLOR[value] ?? "#94a3b8";
    return (
        <span style={{ fontSize: 11, fontWeight: 600, color }}>
            {value.charAt(0).toUpperCase() + value.slice(1)}
        </span>
    );
}

export function MarkDeleteCell({ data, context }: CustomCellRendererProps<RowData>) {
    if (!data || data._isXbrand) return null;
    if ((data._isIncoming && !data._isDbOnly)) return null;
    if ((data._candidateCount ?? 1) <= 1 && !data._isDbOnly) return null;
    // For db_only rows, fall back to _dbIndex as a stable key if _candidateId is null
    const candidateId = data._candidateId ?? (data._isDbOnly ? data._dbIndex : undefined);
    if (candidateId == null) return null;
    const baseRecord = (context?.records as RecordResponse[])?.find((r: RecordResponse) => r.Id === data._id);
    const isApplied = baseRecord?.ReviewStatus === "applied";
    const isChecked = !!context?.deletedCandidatesMap?.get(data._id)?.has(candidateId);

    const overrideOutcome = context?.outcomeOverrideRef?.current?.get(data._id);
    const baseOutcome = resolveFrontendOutcome(baseRecord?.Outcome, baseRecord?.MatchedFranchiseeId);
    const currentOutcome = overrideOutcome ?? baseOutcome;
    const isSelected = data._isDbOnly ? false : isCandidateSelected(
        context?.fileType,
        currentOutcome,
        data._id,
        data._dbIndex ?? 0,
        context?.selectedUnitMap,
        context?.selectedFranchiseeMap,
        data._candidateCount ?? 0
    );
    const isUnitRadioSelected = context?.fileType === FILE_TYPES.unit_address && !data._isDbOnly && context?.selectedUnitMap?.get(data._id) === data._dbIndex;
    const isDisabled = isApplied || isSelected || isUnitRadioSelected || !!context?.saving || !!context?.applyingSelected || !!context?.loading;


    return (
        <div style={{ display: "flex", alignItems: "center", justifyContent: "center", height: "100%" }}>
            <button
                onClick={() => !isDisabled && context?.onToggleMarkDelete?.(data._id, candidateId, data._isDbOnly)}
                disabled={isDisabled}
                title={
                    isApplied
                        ? "Locked — record is applied"
                        : (isSelected || isUnitRadioSelected)
                            ? "Disabled — candidate is currently selected/matched"
                            : data._isDbOnly
                                ? "Delete record from database"
                                : isChecked
                                    ? "Unmark candidate for deletion"
                                    : "Mark candidate for deletion"
                }
                style={{
                    cursor: isDisabled ? "not-allowed" : "pointer",
                    opacity: isDisabled ? 0.4 : 1,
                    border: "none",
                    background: isChecked ? "#fee2e2" : "transparent",
                    borderRadius: "50%",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    color: isChecked ? "#dc2626" : "#64748b",
                    transition: "all 0.2s ease",
                    outline: "none",
                }}
                className={isDisabled ? "" : "hover:bg-slate-100 hover:text-slate-700 active:scale-95"}
            >
                {isChecked ? (
                    <Trash2 size={18} strokeWidth={2.2} />
                ) : (
                    <Trash size={18} strokeWidth={2} />
                )}
            </button>
        </div>
    );
}
