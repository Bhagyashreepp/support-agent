import { expect, test, type Page } from "@playwright/test";

async function ask(page: Page, question: string) {
  await page.getByRole("textbox", { name: "Message" }).fill(question);
  await page.getByRole("button", { name: "Send message" }).click();
}

test("refund and service-credit questions use public policy", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("footer")).toContainText("online");
  await ask(page, "What is the refund policy?");
  await expect(
    page
      .locator(".citation")
      .getByText(/Refund Policy/)
      .first(),
  ).toBeVisible();
  await ask(page, "How long do service credits take?");
  await expect(page.locator(".message.assistant").last()).toContainText("does not specify how long");
  await expect(
    page
      .locator(".citation")
      .getByText(/Service Credit Policy.*Processing time/)
      .first(),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "Verify your demo account" })).toHaveCount(0);
});

test("public questions work after an identity request and New chat resets the session", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("footer")).toContainText("online");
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
  await expect(page.getByRole("region", { name: "Support conversation" })).toHaveCount(1);
  await expect(page.getByRole("textbox", { name: "Message" })).toHaveCount(1);
  await expect(page.locator(".message")).toHaveCount(0);
  expect(new URL(page.url()).searchParams.get("session")).not.toBe(oldSession);
});
test("Pro SLA gives one grounded citation and an answer with no raw markdown headings", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("footer")).toContainText("online");
  await ask(page, "What is the Pro SLA?");
  const response = page.locator(".message.assistant");
  await expect(response.locator(".citation")).toHaveCount(1);
  await expect(response.locator(".citation summary")).toContainText(/Pro.*SLA|SLA.*Pro/i);
  await expect(response.locator("strong")).toHaveText("Response targets");
  await expect(response).toContainText("4 business hours");
  await expect(response).not.toContainText("##");
});
test("Stop is available during a request and completed steps can be reopened", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("footer")).toContainText("online");
  await page.getByRole("textbox", { name: "Message" }).fill("What is the privacy policy?");
  await page.route("**/messages", async (route) => {
    await expect(page.getByRole("button", { name: "Stop" })).toBeVisible();
    await route.continue();
  });
  await page.getByRole("button", { name: "Send message" }).click();
  await expect(page.getByRole("status").getByText("Done", { exact: true })).toBeVisible();
  const steps = page.locator("details.step-timeline");
  await expect(steps).not.toHaveAttribute("open", "");
  await steps.getByText("Live steps", { exact: true }).click();
  await expect(steps).toHaveAttribute("open", "");
});

test("Stop cancels the first request while its response ID is in flight", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator("footer")).toContainText("online");
  await page.getByText("Chaos lab", { exact: true }).click();
  await page.getByLabel(/slow response/i).click();
  await expect(page.getByRole("status")).toContainText("slow_response");
  await page.route("**/messages", async (route) => {
    const response = await route.fetch();
    await page.getByRole("button", { name: "Stop", exact: true }).click();
    await expect(page.getByRole("status").getByText("Stopping…", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Stop", exact: true })).toBeDisabled();
    await route.fulfill({ response });
  });
  await ask(page, "What is the privacy policy?");
  await expect(page.getByRole("status").getByText("Cancelled", { exact: true })).toBeVisible();
});
