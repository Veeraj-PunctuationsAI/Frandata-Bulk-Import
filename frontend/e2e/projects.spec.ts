import { test, expect } from "./support/fixtures";
import { makeProject } from "./support/mockApi";

test.describe("Projects, records & apply", () => {
  test("E2E-PRJ-01 projects list shows imported files", async ({ page, api, loginAs }) => {
    api.projects.push(makeProject({ Id: 2, ProjectId: "proj-002", FileName: "hq_offices.xlsx", FileType: "hq_address", Status: "completed" }));
    await loginAs("reviewer");
    await page.goto("/projects");
    await expect(page.getByText("spring_units.xlsx").first()).toBeVisible();
    await expect(page.getByText("hq_offices.xlsx").first()).toBeVisible();
  });

  test("E2E-PRJ-02 opening a project loads its records", async ({ page, api, loginAs }) => {
    await loginAs("reviewer");
    await page.goto("/projects/proj-001");
    await expect(page.getByRole("heading", { name: "spring_units.xlsx" })).toBeVisible();
    await expect(page.getByText("Showing 3 of 3 records").first()).toBeVisible();
    await expect(page.locator(".ag-center-cols-container [role='row']")).toHaveCount(3);
    await expect(page.getByRole("button", { name: "1 Pending" })).toBeVisible();
    await expect(page.getByRole("button", { name: "2 Approved" })).toBeVisible();
    expect(api.callsTo("GET", /^\/imports\/proj-001\/records$/).length).toBeGreaterThan(0);
  });

  test("E2E-PRJ-03 unknown project goes to the not-found page", async ({ page, api, loginAs }) => {
    await loginAs("reviewer");
    await page.goto("/projects/does-not-exist");
    await expect(page).toHaveURL(/\/not-found$/);
  });

  test("E2E-PRJ-04 apply all approved records queues an apply job", async ({ page, api, loginAs }) => {
    await loginAs("admin");
    await page.goto("/projects/proj-001");
    await expect(page.getByText("Showing 3 of 3 records").first()).toBeVisible();
    await page.getByRole("button", { name: "Apply to DB" }).click();
    await expect(page.getByText("Apply records to database?")).toBeVisible();
    await page.getByLabel("All approved records").check();
    await page.getByRole("button", { name: "Yes, Apply to DB" }).first().click();
    const finalConfirm = page.getByText("Are you sure?");
    if (await finalConfirm.isVisible().catch(() => false)) {
      await page.getByRole("button", { name: "Yes, Apply to DB" }).last().click();
    }
    await expect(page.getByText("Apply job queued")).toBeVisible();
    const apply = api.callsTo("POST", /^\/imports\/proj-001\/apply$/);
    expect(apply).toHaveLength(1);
    expect(apply[0].body).toBeNull();
  });

  test("E2E-PRJ-05 apply is blocked while the project is still processing", async ({ page, api, loginAs }) => {
    api.projects[0].Status = "processing";
    await loginAs("admin");
    await page.goto("/projects/proj-001");
    await expect(page.getByText("Showing 3 of 3 records").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Apply to DB" })).toBeDisabled();
  });

  test("E2E-PRJ-06 apply is disabled when the project has no records", async ({ page, api, loginAs }) => {
    api.records = [];
    await loginAs("admin");
    await page.goto("/projects/proj-001");
    await expect(page.getByText("spring_units.xlsx").first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Apply to DB" })).toBeDisabled();
  });
});
