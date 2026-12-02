import { expect, test } from "@playwright/test";

test("mock refund flow blocks unverified access, verifies, confirms, and restores", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("footer")).toContainText("online");
  await expect(page.getByRole("heading", { name: "How can we help?" })).toBeVisible();
  await page.getByRole("button", { name: /Refund my last invoice/ }).click();
  await expect(page.getByRole("heading", { name: "Verify your demo account" })).toBeVisible();
  await expect(page.getByText(/until identity is verified/)).toBeVisible();

  await page.getByText("Demo accounts", { exact: true }).click();
  await page
    .locator(".demo-account")
    .filter({ hasText: "priya.pro@example.test" })
    .getByRole("button", { name: "Use account" })
    .click();
  await expect(page.getByLabel("Email")).toHaveValue("priya.pro@example.test");
  await page.getByRole("button", { name: "Verify and continue" }).click();

  await expect(page.getByRole("heading", { name: /Confirm simulated issue refund/i })).toBeVisible();
  await expect(page.getByText("Awaiting confirmation", { exact: true })).toBeVisible();
  await page.getByText("Live steps", { exact: true }).click();
  await expect(page.getByText("Verifying identity…")).toBeVisible();
  await expect(page.getByText("Retrieving policy docs…")).toBeVisible();
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(
    page.locator(".message.assistant").getByText(/Refund allowed: Pro, active contract, within 30-day window/),
  ).toBeVisible();
  await expect(page.getByText(/Refund Policy · Refund Policy > Eligibility/)).toBeVisible();
  await expect(page.getByText(/Resolved · confirmed/)).toBeVisible();

  await page.getByRole("button", { name: "Observe" }).click();
  await expect(page.getByRole("heading", { name: "Retrieved chunks with scores" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Tools and results" })).toBeVisible();
  await expect(page.getByText(/fetch_tier_docs · \d+ ms/)).toBeVisible();
  await page.getByRole("tab", { name: "Tokens & Cost" }).click();
  await expect(page.getByRole("heading", { name: "Session totals" })).toBeVisible();
  await expect(page.getByText(/estimate · table 2026-11-01/)).toBeVisible();

  await page.reload();
  await expect(
    page.locator(".message.assistant").getByText(/Refund allowed: Pro, active contract, within 30-day window/),
  ).toBeVisible();
  await expect(page.getByText(/Resolved · confirmed/)).toHaveCount(1);
  await expect(page.getByText(/Verified · cus_pro_active/)).toBeVisible();
});
