import { expect, test, type Page } from "@playwright/test";

async function ask(page: Page, question: string) {
  await page.getByRole("textbox", { name: "Message" }).fill(question);
  await page.getByRole("button", { name: "Send message" }).click();
}

test("refund and service-credit questions use public policy", async ({ page }) => {
  await page.goto("/");
  await ask(page, "What is the refund policy?");
  await expect(page.locator(".citation").getByText(/Refund Policy/).first()).toBeVisible();
  await ask(page, "How long do service credits take?");
  await expect(page.locator(".citation").getByText(/Service Credit/).first()).toBeVisible();
  await expect(page.getByRole("heading", { name: "Verify your demo account" })).toHaveCount(0);
});

