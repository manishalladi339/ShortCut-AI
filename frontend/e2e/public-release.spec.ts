import { expect, test } from "@playwright/test";

async function chooseEnglish(page: import("@playwright/test").Page) {
  await page.goto("/");
  await expect(page.getByTestId("language-en")).toBeVisible();
  await page.getByTestId("language-en").click();
  await page.getByTestId("language-continue").click();
  await expect(page.getByTestId("welcome-title")).toBeVisible();
}
test("email user chooses language and enters simplified creator", async ({ page }) => {
  const email = `e2e-${Date.now()}@shortcut.ai`;
  await chooseEnglish(page);
  await page.getByTestId("welcome-signup-button").click();
  await page.getByTestId("auth-name-input").fill("Release Test");
  await page.getByTestId("auth-email-input").fill(email);
  await page.getByTestId("auth-password-input").fill("ReleaseTest123!");
  await page.getByTestId("auth-signup-submit-button").click();
  await expect(page.getByTestId("signup-error")).toBeVisible();
  await page.getByTestId("signup-terms-switch").click();
  await page.getByTestId("auth-signup-submit-button").click();
  await expect(page.getByTestId("dashboard-new-project")).toBeVisible();
  await page.getByTestId("dashboard-new-project").click();
  await expect(page.getByTestId("create-media-picker")).toBeVisible();
  await expect(page.getByTestId("create-idea")).toBeVisible();
  await expect(page.getByTestId("create-basic-button")).toBeVisible();
});
test("language selection persists before account creation", async ({ page }) => {
  await page.goto("/");
  await page.getByTestId("language-te").click();
  await page.getByTestId("language-continue").click();
  await expect(page.getByTestId("welcome-title")).toHaveText("మీ కథ, మీ ఇష్టం.");
  await page.reload();
  await expect(page.getByTestId("welcome-title")).toHaveText("మీ కథ, మీ ఇష్టం.");
});
test("legal pages are reachable before signup", async ({ page }) => {
  await chooseEnglish(page);
  await page.getByTestId("welcome-signup-button").click();
  await page.getByText("Terms of Service", {exact:true}).click();
  await expect(page.getByTestId("legal-page-title")).toHaveText("Terms of Service");
  await page.goBack();
  await page.getByText("Privacy Policy", {exact:true}).click();
  await expect(page.getByTestId("legal-page-title")).toHaveText("Privacy Policy");
});
