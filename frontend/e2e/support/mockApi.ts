import type { Page, Route, Request } from "@playwright/test";

/**
 * In-browser fake of the FastAPI backend (/api/v1/**).
 * Holds a small, mutable state so specs can assert on what the UI sent.
 */

export type Role = "admin" | "reviewer" | "uploader";

export const USERS: Record<Role, { email: string; password: string; name: string }> = {
  admin: { email: "admin@e2e.test", password: "e2e-admin-pass", name: "Ada Admin" },
  reviewer: { email: "reviewer@e2e.test", password: "e2e-reviewer-pass", name: "Rita Reviewer" },
  uploader: { email: "uploader@e2e.test", password: "e2e-uploader-pass", name: "Uma Uploader" },
};

const now = new Date().toISOString();

export function makeProject(over: Record<string, any> = {}) {
  return {
    Id: 1,
    ProjectId: "proj-001",
    TaskId: null,
    FileName: "spring_units.xlsx",
    FileType: "unit_address",
    SubType: null,
    Status: "review",
    TotalRows: 3,
    ProcessedRows: 3,
    ApprovedCount: 2,
    PendingCount: 1,
    RejectedCount: 0,
    AppliedCount: 0,
    ArchivedCount: 0,
    EditedCount: 0,
    NeedReview: 1,
    NewRecords: 1,
    ErrorMessage: null,
    CreatedAt: now,
    CompletedAt: null,
    ...over,
  };
}

export function makeRecord(id: number, over: Record<string, any> = {}) {
  return {
    Id: id,
    ProjectId: "proj-001",
    ProjectName: "spring_units.xlsx",
    RowNumber: id + 1,
    MatchType: "exact_match",
    Outcome: "existing_unit_existing_franchisee",
    ConfidenceScore: 100,
    MatchedFranchiseeId: 8525,
    MatchedUnitId: 100 + id,
    IncomingData: {
      BrandName: "PIZZA PALACE", Fruns: 1001, UnitCompanyName: "GRAHAM LLC",
      Address1: `${100 + id} MAIN ST`, City: "SPRINGFIELD", State: "IL", Zip: "62701",
      ContactName: "BRANDON GRAHAM", UnitPhone: "217-555-0100",
    },
    ExistingData: [],
    MatchDetail: {
      rule_slug: "30_all_fields_match_single_contact",
      rule_name: "Rule: (30) All fields match — full unit update",
      match_pass: "raw_exact",
      scores: { addr: 100, unit_company: 100, contact: 100 },
      actions: [],
    },
    AiReasoning: null,
    ReviewStatus: "approved",
    ReviewedBy: null,
    ReviewedAt: null,
    RejectionReason: null,
    EditedData: null,
    ...over,
  };
}

export interface Call {
  method: string;
  path: string;
  query: URLSearchParams;
  body: any;
  rawBody: Buffer | null;
}

export class MockApi {
  projects = [makeProject()];
  records = [
    makeRecord(1),
    makeRecord(2, { MatchType: "fuzzy_match", ConfidenceScore: 94 }),
    makeRecord(3, {
      MatchType: "need_review", Outcome: "review", ReviewStatus: "pending",
      MatchDetail: { rule_slug: "no_ai_needs_review", rule_name: "Needs review", match_pass: "fuzzy_norm", scores: { addr: 85 }, actions: [] },
    }),
  ];
  calls: Call[] = [];
  unhandled: string[] = [];
  /** Per-test overrides: key "METHOD /path-regex" -> handler */
  overrides: Array<{ method: string; pattern: RegExp; handler: (c: Call) => { status?: number; json?: any; body?: string; contentType?: string } }> = [];

  on(method: string, pattern: RegExp, handler: (c: Call) => { status?: number; json?: any; body?: string; contentType?: string }) {
    this.overrides.unshift({ method: method.toUpperCase(), pattern, handler });
    return this;
  }

  callsTo(method: string, pattern: RegExp) {
    return this.calls.filter((c) => c.method === method.toUpperCase() && pattern.test(c.path));
  }

  async install(page: Page) {
    await page.route("**/api/v1/**", (route) => this.handle(route));
  }

  private async handle(route: Route) {
    const req: Request = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace(/^\/api\/v1/, "").replace(/\/+$/, "") || "/";
    const rawBody = req.postDataBuffer();
    let body: any = null;
    try { body = rawBody ? JSON.parse(rawBody.toString("utf8")) : null; } catch { body = null; }
    const call: Call = { method: req.method(), path, query: url.searchParams, body, rawBody };
    this.calls.push(call);

    for (const o of this.overrides) {
      if (o.method === call.method && o.pattern.test(path)) return this.reply(route, o.handler(call));
    }
    const res = this.route(call);
    if (res === undefined) {
      this.unhandled.push(`${call.method} ${path}`);
      return this.reply(route, { json: {} });
    }
    return this.reply(route, res);
  }

  private reply(route: Route, r: { status?: number; json?: any; body?: string; contentType?: string }) {
    if (r.json !== undefined) return route.fulfill({ status: r.status ?? 200, json: r.json });
    return route.fulfill({ status: r.status ?? 200, body: r.body ?? "", contentType: r.contentType ?? "text/plain" });
  }

  private route(c: Call): { status?: number; json?: any; body?: string; contentType?: string } | undefined {
    const { method: m, path: p } = c;

    // ── Auth ──
    if (m === "POST" && p === "/auth/login") {
      const role = (Object.keys(USERS) as Role[]).find(
        (r) => USERS[r].email === c.body?.email && USERS[r].password === c.body?.password,
      );
      if (!role) return { status: 401, json: { detail: "Invalid email or password" } };
      const u = USERS[role];
      return { json: { access_token: `token-${role}`, token_type: "bearer", role, name: u.name, email: u.email } };
    }
    if (m === "GET" && p === "/auth/me") return { json: { Id: "u1", Name: "E2E", Email: "e2e@e2e.test", Role: "admin", IsActive: true } };
    if (m === "GET" && p === "/users/me/preferences") return { json: { preferences: {} } };

    // ── Dashboard / audit ──
    if (m === "GET" && p === "/audit/dashboard")
      return { json: { TotalBatches: this.projects.length, OpenProjects: 1, RecentBatches: this.projects } };
    if (m === "GET" && p.startsWith("/audit/")) return { json: { Items: [], Total: 0 } };

    // ── Imports ──
    if (m === "GET" && p === "/imports/tasks/active") return { json: [] };
    if (m === "GET" && /^\/imports\/tasks\/[^/]+\/status$/.test(p))
      return { json: { TaskId: p.split("/")[3], Status: "SUCCESS", Progress: null, Result: {} } };
    if (m === "POST" && p === "/imports/analyze")
      return { json: { ProjectId: "proj-new", FileName: "upload.xlsx", FileType: "unit_address", SheetName: "Sheet1", Warnings: [] } };
    if (m === "POST" && p === "/imports/process")
      return { json: { TaskId: "task-1", ProjectId: c.body?.ProjectId ?? "proj-new", Message: "queued" } };
    if (m === "GET" && p === "/imports/template")
      return { body: "PK-fake-xlsx", contentType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" };
    if (m === "GET" && p === "/imports") {
      const status = c.query.get("status");
      const items = status ? this.projects.filter((x) => x.Status === status) : this.projects;
      return { json: { Items: items, Total: items.length } };
    }
    let mm = p.match(/^\/imports\/([^/]+)(\/.*)?$/);
    if (mm) {
      const [, pid, rest = ""] = mm;
      const proj = this.projects.find((x) => x.ProjectId === pid);
      if (!proj) return { status: 404, json: { detail: "Project not found" } };
      if (m === "GET" && rest === "") return { json: proj };
      if (m === "GET" && rest === "/records") {
        let items = this.records.filter((r) => r.ProjectId === pid);
        const rs = c.query.get("review_status");
        if (rs) items = items.filter((r) => rs.split(",").includes(r.ReviewStatus));
        const mt = c.query.get("match_type");
        if (mt) items = items.filter((r) => mt.split(",").includes(r.MatchType));
        return { json: { Items: items, Total: items.length, Skip: 0, Limit: 100 } };
      }
      if (m === "GET" && rest === "/brands") return { json: [{ BrandName: "PIZZA PALACE", Fruns: 1001, Count: this.records.length }] };
      if (m === "GET" && rest === "/outcome-stats") {
        const map = new Map<string, any>();
        for (const r of this.records) {
          const k = `${r.Outcome}|${r.MatchType}|${r.ReviewStatus}`;
          map.set(k, { Outcome: r.Outcome, MatchType: r.MatchType, ReviewStatus: r.ReviewStatus, Count: (map.get(k)?.Count ?? 0) + 1 });
        }
        return { json: [...map.values()] };
      }
      if (m === "POST" && rest === "/apply") return { json: { TaskId: "apply-task-1", ProjectId: pid, Message: "queued" } };
      if (m === "POST" && rest === "/refresh-matching") return { json: { TaskId: "refresh-1", ProjectId: pid, Message: "queued" } };
      if (m === "POST" && rest === "/cancel") return { json: { message: "cancelled" } };
      if (m === "DELETE" && rest === "") return { status: 202, json: { TaskId: "del-1", ProjectId: pid, Message: "deleting" } };
    }

    // ── Review ──
    mm = p.match(/^\/review\/records\/(\d+)$/);
    if (mm) {
      const rec = this.records.find((r) => r.Id === Number(mm![1]));
      if (!rec) return { status: 404, json: { detail: "Record not found" } };
      if (m === "PATCH") Object.assign(rec, { ReviewStatus: c.body?.ReviewStatus ?? rec.ReviewStatus, Outcome: c.body?.NewOutcome ?? rec.Outcome });
      return { json: rec };
    }
    if (m === "GET" && /^\/review\/[^/]+\/queue$/.test(p)) return { json: { Items: this.records.filter((r) => r.ReviewStatus === "pending"), Total: 1 } };

    // ── Brands / settings / users ──
    if (m === "GET" && p === "/brands") return { json: { Items: [], Total: 0 } };
    if (m === "GET" && p === "/settings") return { json: [] };
    if (m === "GET" && p === "/users") return { json: [] };

    return undefined;
  }
}
