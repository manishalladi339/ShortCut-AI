import { expect, test } from "@playwright/test";

async function chooseEnglish(page: import("@playwright/test").Page) {
  await page.goto("/");
  await expect(page.getByTestId("language-en")).toBeVisible();
  await page.getByTestId("language-en").click();
  await page.getByTestId("language-continue").click();
  await expect(page.getByTestId("welcome-title")).toBeVisible();
}
test("email user chooses language and creates a real no-credit video", async ({ page }) => {
  test.setTimeout(340_000);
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
  const chooser = page.waitForEvent("filechooser");
  await page.getByTestId("create-file-picker").click();
  await (await chooser).setFiles(["e2e-fixtures/blue.mp4","e2e-fixtures/red.mp4"]);
  await expect(page.getByText("1. blue.mp4")).toBeVisible();
  await expect(page.getByText("2. red.mp4")).toBeVisible();
  await page.getByTestId("create-basic-button").click();
  const video = page.getByTestId("rendered-video");
  await expect(video.or(page.getByTestId("create-error"))).toBeVisible({timeout:150_000});
  const createError=page.getByTestId("create-error");
  if(await createError.isVisible())throw new Error("Creation failed: "+await createError.innerText());
  await expect(video).toBeVisible();
  await expect(page.getByTestId("approve-final-export")).toBeVisible();
  await expect(video).toHaveAttribute("controlslist", /nodownload/);
  const url = await video.getAttribute("src");
  expect(url).toBeTruthy();
  const output = await page.request.get(url!);
  expect(output.ok()).toBeTruthy();
  expect((await output.body()).byteLength).toBeGreaterThan(1000);
  if(url!.includes("/_local-storage/")){
    expect((await page.request.get(url!.split("?")[0])).status()).toBe(403);
  }
  // Refresh the same authorized artifact without asking the renderer or AI
  // to create anything. Protected controls must remain in force.
  const refreshed=page.waitForResponse(r=>r.request().method()==="GET"&&/\/exports\/[^/?]+$/.test(r.url())&&r.ok());
  await page.getByTestId("refresh-playback").click();
  const artifact=await (await refreshed).json();
  expect(artifact.preview_url).toBeTruthy();
  expect(artifact.download_url).toBeNull();
  await expect(video).toHaveAttribute("src",artifact.preview_url);
  await expect(video).toHaveAttribute("controlslist",/nodownload/);
  await expect(page.getByText("Watch or download", {exact:true})).toHaveCount(0);
  // Approval is the only action in this flow that requests a clean artifact.
  await page.getByTestId("approve-final-export").click();
  await expect(page.getByText("Watch or download", {exact:true})).toBeVisible({timeout:150_000});
  await expect(video).not.toHaveAttribute("src", url!);
  await expect(page.getByTestId("approve-final-export")).toHaveCount(0);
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
