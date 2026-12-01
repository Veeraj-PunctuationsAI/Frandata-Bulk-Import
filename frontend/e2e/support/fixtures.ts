import { test as base, expect, type Page } from "@playwright/test";
import * as XLSX from "xlsx";
import { MockApi, USERS, type Role } from "./mockApi";

/** Put a signed-in user into the persisted auth store before the app boots. */
async function seedSession(page: Page, role: Role) {
  const u = USERS[role];
  const state = {
    state: {
      user: { Id: u.email, Name: u.name, Email: u.email, Role: role, IsActive: true },
      token: `token-${role}`,
      isAuthenticated: true,
    },
    version: 0,
  };
  // Seed once per tab so a later logout + reload is not undone.
  await page.addInitScript((s) => {
    if (sessionStorage.getItem("e2e-seeded")) return;
    localStorage.setItem("auth-storage", s);
    sessionStorage.setItem("e2e-seeded", "1");
  }, JSON.stringify(state));
}

/** Build an .xlsx in memory: header row + data rows. */
export function xlsxFile(name: string, header: string[], rows: (string | number)[][] = [], sheets = ["Sheet1"]) {
  const wb = XLSX.utils.book_new();
  for (const s of sheets) XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([header, ...rows]), s);
  const buffer = XLSX.write(wb, { type: "buffer", bookType: "xlsx" }) as Buffer;
  return { name, mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", buffer };
}

export const UNIT_HEADER = [
  "Fruns", "BrandName", "Program", "UnitCompanyName", "UnitPhone", "ContactName", "Address1", "City", "State", "Zip",
];

type Fixtures = {
  api: MockApi;
  loginAs: (role: Role) => Promise<void>;
};

export const test = base.extend<Fixtures>({
  api: async ({ page }, use) => {
    const api = new MockApi();
    await api.install(page);
    await use(api);
  },
  loginAs: async ({ page }, use) => {
    await use((role: Role) => seedSession(page, role));
  },
});

export { expect, USERS };
