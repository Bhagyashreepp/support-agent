import { expect, test, type Page } from "@playwright/test";

async function ask(page: Page, question: string) {
  await page.getByRole("textbox", { name: "Message" }).fill(question);
  await page.getByRole("button", { name: "Send message" }).click();
}

test("refund and service-credit questions use public policy", async ({ page }) => {
  await page.goto("/");
  await ask(page, "What is the refund policy?");
  await expect(
    page
      .locator(".citation")
      .getByText(/Refund Policy/)
      .first(),
  ).toBeVisible();
  await ask(page, "How long do service credits take?");
  await expect(
    page
      .locator(".citation")
      .getByText(/Service Credit/)
      .first(),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "Verify your demo account" })).toHaveCount(0);
});

test("public questions work after an identity request and New chat resets the session", async ({ page }) => {
  await page.goto("/");
  await ask(page, "Refund my last invoice");
  await expect(page.getByRole("heading", { name: "Verify your demo account" })).toBeVisible();
  const oldSession = new URL(page.url()).searchParams.get("session");
  await ask(page, "What is the refund policy?");
  await expect(
    page
      .locator(".citation")
      .getByText(/Refund Policy/)
      .first(),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "Verify your demo account" })).toBeVisible();
  await page.getByRole("button", { name: "New chat" }).click();
  await expect(page.getByRole("heading", { name: "How can we help?" })).toBeVisible();
  expect(new URL(page.url()).searchParams.get("session")).not.toBe(oldSession);
});
test("Pro SLA gives one grounded citation and an answer with no raw markdown headings", async ({ page }) => {
  await page.goto("/");
  await ask(page, "What is the Pro SLA?");
  const response = page.locator(".message.assistant");
  await expect(response.locator(".citation")).toHaveCount(1);
  await expect(response.locator(".citation summary")).toContainText(/Pro.*SLA|SLA.*Pro/i);
  await expect(response.locator(":scope > p").first()).not.toContainText(/##|I found the applicable/);
});
