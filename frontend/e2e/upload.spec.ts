import { test, expect, xlsxFile, UNIT_HEADER } from "./support/fixtures";

const ROW = [1001, "PIZZA PALACE", "Franchise", "GRAHAM LLC", "217-555-0100", "BRANDON GRAHAM", "100 MAIN ST", "SPRINGFIELD", "IL", "62701"];

test.describe("Upload & import", () => {
  test.beforeEach(async ({ page, api, loginAs }) => {
    await loginAs("uploader");
    await page.goto("/");
    await expect(page.getByText("Upload New Data")).toBeVisible();
  });

  test("E2E-UP-01 a non-.xlsx file is rejected in the browser", async ({ page, api }) => {
    await page.locator('input[type="file"]').setInputFiles({ name: "units.csv", mimeType: "text/csv", buffer: Buffer.from("a,b\n1,2") });
    await expect(page.getByRole("alert")).toContainText("Invalid file type. Allowed: .xlsx");
    expect(api.callsTo("POST", /^\/imports\/analyze$/)).toHaveLength(0);
  });

  test("E2E-UP-02 unit address file: validate, confirm and start the import", async ({ page, api }) => {
    await page.locator('input[type="file"]').setInputFiles(xlsxFile("spring_units.xlsx", UNIT_HEADER, [ROW]));
    await expect(page.getByText("spring_units.xlsx")).toBeVisible();
    await page.getByRole("button", { name: "Validate sheet" }).click();
    await expect(page.getByText("Columns validated. Ready to import.")).toBeVisible();

    const analyze = api.callsTo("POST", /^\/imports\/analyze$/);
    expect(analyze).toHaveLength(1);
    const form = analyze[0].rawBody!.toString("latin1");
    expect(form).toContain('name="file_type"');
    expect(form).toMatch(/name="file_type"\r\n\r\nunit_address/);
    expect(form).toMatch(/name="sheet_name"\r\n\r\nSheet1/);

    await page.getByRole("button", { name: /Confirm & Import/ }).click();
    await expect(page.getByText("Import started successfully")).toBeVisible();
    const process = api.callsTo("POST", /^\/imports\/process$/);
    expect(process).toHaveLength(1);
    expect(process[0].body).toEqual({ ProjectId: "proj-new", SheetName: "Sheet1" });
  });

  test("E2E-UP-03 workbook with several sheets lets the user pick one", async ({ page, api }) => {
    await page.locator('input[type="file"]').setInputFiles(xlsxFile("multi.xlsx", UNIT_HEADER, [ROW], ["Notes", "Units"]));
    await page.getByRole("combobox").last().click();
    await page.getByRole("option", { name: "Units" }).click();
    await page.getByRole("button", { name: "Validate sheet" }).click();
    await expect(page.getByText("Columns validated. Ready to import.")).toBeVisible();
    expect(api.callsTo("POST", /^\/imports\/analyze$/)[0].rawBody!.toString("latin1")).toMatch(/name="sheet_name"\r\n\r\nUnits/);
  });

  test("E2E-UP-04 server-side column errors are shown to the user", async ({ page, api }) => {
    api.on("POST", /^\/imports\/analyze$/, () => ({ status: 422, json: { detail: "Missing required columns: UnitPhone, Zip" } }));
    await page.locator('input[type="file"]').setInputFiles(xlsxFile("bad.xlsx", ["Fruns", "BrandName"], [[1, "X"]]));
    await page.getByRole("button", { name: "Validate sheet" }).click();
    await expect(page.getByRole("alert")).toContainText("Missing required columns: UnitPhone, Zip");
    expect(api.callsTo("POST", /^\/imports\/process$/)).toHaveLength(0);
  });

  test("E2E-UP-05 analyzer warnings are listed before importing", async ({ page, api }) => {
    api.on("POST", /^\/imports\/analyze$/, () => ({
      json: { ProjectId: "proj-new", FileName: "x.xlsx", FileType: "unit_address", SheetName: "Sheet1", Warnings: ["Unknown columns will be ignored: Foo"] },
    }));
    await page.locator('input[type="file"]').setInputFiles(xlsxFile("x.xlsx", [...UNIT_HEADER, "Foo"], [[...ROW, "bar"]]));
    await page.getByRole("button", { name: "Validate sheet" }).click();
    await expect(page.getByText("Unknown columns will be ignored: Foo")).toBeVisible();
  });

  test("E2E-UP-06 partial update sends the chosen sub-type", async ({ page, api }) => {
    await page.getByRole("radiogroup", { name: "Import type" }).getByText("Partial Update").click();
    await page.getByRole("combobox").first().click();
    await page.getByRole("option", { name: /by Unit ID/ }).click();
    await page.locator('input[type="file"]').setInputFiles(xlsxFile("phones.xlsx", ["UnitId", "UnitPhone"], [[123, "703-555-0100"]]));
    await page.getByRole("button", { name: "Validate sheet" }).click();
    await expect(page.getByText("Columns validated. Ready to import.")).toBeVisible();
    const form = api.callsTo("POST", /^\/imports\/analyze$/)[0].rawBody!.toString("latin1");
    expect(form).toMatch(/name="file_type"\r\n\r\npartial_update/);
    expect(form).toMatch(/name="sub_type"\r\n\r\nphone_by_unit_id/);
  });

  test("E2E-UP-07 cancel after validation returns to the empty upload box", async ({ page, api }) => {
    await page.locator('input[type="file"]').setInputFiles(xlsxFile("u.xlsx", UNIT_HEADER, [ROW]));
    await page.getByRole("button", { name: "Validate sheet" }).click();
    await page.getByRole("button", { name: "Cancel" }).click();
    await expect(page.getByText("Drag and drop your Excel file here")).toBeVisible();
    expect(api.callsTo("POST", /^\/imports\/process$/)).toHaveLength(0);
  });
});
