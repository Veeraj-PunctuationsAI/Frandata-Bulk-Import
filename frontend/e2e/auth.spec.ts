import { test, expect, USERS } from "./support/fixtures";

test.describe("Login & session", () => {
  test("E2E-AUTH-01 unauthenticated user is redirected to /login", async ({ page, api }) => {
    await page.goto("/projects");
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByPlaceholder("you@company.com")).toBeVisible();
  });

  const landing = { admin: /\/$/, reviewer: /\/projects$/, uploader: /\/$/ } as const;
  for (const role of ["admin", "reviewer", "uploader"] as const) {
    test(`E2E-AUTH-02 ${role} logs in and lands on the right page`, async ({ page, api }) => {
      await page.goto("/login");
      await page.getByPlaceholder("you@company.com").fill(USERS[role].email);
      await page.locator('input[type="password"]').fill(USERS[role].password);
      await page.getByRole("button", { name: /sign in|log in|login/i }).click();
      await expect(page).toHaveURL(landing[role]);
      const login = api.callsTo("POST", /^\/auth\/login$/);
      expect(login).toHaveLength(1);
      expect(login[0].body).toEqual({ email: USERS[role].email, password: USERS[role].password });
    });
  }

  test("E2E-AUTH-03 wrong password shows an error and stays on /login", async ({ page, api }) => {
    await page.goto("/login");
    await page.getByPlaceholder("you@company.com").fill(USERS.admin.email);
    await page.locator('input[type="password"]').fill("wrong-password");
    await page.getByRole("button", { name: /sign in|log in|login/i }).click();
    await expect(page.getByText("Invalid email or password").first()).toBeVisible();
    await expect(page).toHaveURL(/\/login$/);
  });

  test("E2E-AUTH-04 logout clears the session", async ({ page, api, loginAs }) => {
    await loginAs("admin");
    await page.goto("/projects");
    await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
    await page.getByRole("button", { name: new RegExp(USERS.admin.name) }).click();
    await page.getByRole("menuitem", { name: "Sign Out" }).click();
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByText("You have been signed out")).toBeVisible();
    await page.goto("/projects");
    await expect(page).toHaveURL(/\/login$/);
  });

  test("E2E-AUTH-05 an expired token (401) logs the user out", async ({ page, api, loginAs }) => {
    api.on("GET", /^\/imports$/, () => ({ status: 401, json: { detail: "Token expired" } }));
    await loginAs("admin");
    await page.goto("/projects");
    await expect(page).toHaveURL(/\/login$/);
  });
});
