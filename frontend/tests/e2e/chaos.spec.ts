import { expect, test } from "@playwright/test";

test("LLM timeout chaos shows fallback and marked observability span", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("footer")).toContainText("online");
  await page.getByText("Chaos lab", { exact: true }).click();
  await page.getByLabel("LLM timeout").click();
  await expect(page.getByRole("status")).toContainText("llm_timeout");
  await page.getByPlaceholder("Ask Acme Support anything…").fill("What is the refund policy?");
  await page.getByRole("button", { name: "Send message" }).click();
  await expect(page.getByText(/AI service is taking too long or is rate-limited/)).toBeVisible();
  await page.getByRole("button", { name: "Observe" }).click();
  await expect(page.getByText(/CHAOS \/ llm \/ degraded/)).toBeVisible();
  await expect(page.getByText("llm: open")).toBeVisible();
});
