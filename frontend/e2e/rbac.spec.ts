import { test, expect } from "./support/fixtures";

const nav = (page: import("@playwright/test").Page, label: string) =>
  page.getByRole("link", { name: new RegExp(`^${label}$`) });

test.describe("Role-based access", () => {
  test("E2E-RBAC-01 admin sees Report and Settings", async ({ page, api, loginAs }) => {
    await loginAs("admin");
    await page.goto("/");
    await expect(nav(page, "Dashboard").first()).toBeVisible();
    await expect(nav(page, "Report").first()).toBeVisible();
    await expect(nav(page, "Settings").first()).toBeVisible();
  });

  for (const role of ["reviewer", "uploader"] as const) {
    test(`E2E-RBAC-02 ${role} does not see Report or Settings`, async ({ page, api, loginAs }) => {
      await loginAs(role);
      await page.goto("/");
      await expect(nav(page, "Projects").first()).toBeVisible();
      await expect(nav(page, "Report")).toHaveCount(0);
      await expect(nav(page, "Settings")).toHaveCount(0);
    });

    for (const path of ["/settings", "/report"]) {
      test(`E2E-RBAC-03 ${role} opening ${path} is sent to access denied`, async ({ page, api, loginAs }) => {
        await loginAs(role);
        await page.goto(path);
        await expect(page).toHaveURL(/\/access-denied$/);
      });
    }
  }

  test("E2E-RBAC-04 every role can see the upload section", async ({ page, api, loginAs }) => {
    for (const role of ["admin", "reviewer", "uploader"] as const) {
      await loginAs(role);
      await page.goto("/");
      await expect(page.getByText("Upload New Data")).toBeVisible();
    }
  });

  test("E2E-RBAC-05 uploader cannot use Apply to DB (backend forbids uploaders from applying)", async ({ page, api, loginAs }) => {
    test.fail(true, "DEFECT: the Apply to DB button has no role check in ProjectRecordsPage, so uploaders can click it");
    await loginAs("uploader");
    await page.goto("/projects/proj-001");
    const apply = page.getByRole("button", { name: "Apply to DB" });
    await expect(page.getByText("spring_units.xlsx").first()).toBeVisible();
    await expect(apply).toHaveCount(0);
  });
});
