import { test, expect } from "@playwright/test";

/**
 * @live smoke tests against a real deployment (no mocks).
 * Run with:  E2E_BASE_URL=https://staging.example.com E2E_ADMIN_EMAIL=... E2E_ADMIN_PASSWORD=... npm run e2e:live
 * Use test accounts only. Each role is skipped when its credentials are not set.
 */
const roles = ["admin", "reviewer", "uploader"] as const;

for (const role of roles) {
  const email = process.env[`E2E_${role.toUpperCase()}_EMAIL`];
  const password = process.env[`E2E_${role.toUpperCase()}_PASSWORD`];

  test(`@live ${role} can sign in and open Projects`, async ({ page }) => {
    test.skip(!email || !password, `E2E_${role.toUpperCase()}_EMAIL / _PASSWORD not set`);
    await page.goto("/login");
    await page.getByPlaceholder("you@company.com").fill(email!);
    await page.locator('input[type="password"]').fill(password!);
    await page.getByRole("button", { name: /sign in|log in|login/i }).click();
    await expect(page).not.toHaveURL(/\/login$/);
    await page.goto("/projects");
    await expect(page.getByRole("heading", { name: "Projects" })).toBeVisible();
  });
}
