import { test as base, expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

export const issuerService = required("GLINEAGE_ISSUER_UI");
export const localService = required("GLINEAGE_LOCAL_UI");

function required(name: string) {
  const value = process.env[name];
  if (!value) throw new Error(`Set ${name}. tools/interface_tests.py sets it when it starts the services.`);
  return value;
}

/** Every page must keep to the Content Security Policy, so a refused script or style fails the test. */
export const test = base.extend<{ policyViolations: string[] }>({
  policyViolations: async ({ page }, use) => {
    const refused: string[] = [];
    page.on("console", (message) => {
      if (message.text().includes("Content Security Policy")) refused.push(message.text());
    });
    await use(refused);
    expect(refused).toEqual([]);
  },
});

export { expect };

/** WCAG 2.2 AA, as the accessibility decision sets it. */
export async function accessible(page: Page) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(results.violations.map((item) => `${item.id}: ${item.help}`)).toEqual([]);
}

/** Sign in through the test identity provider as a user with the given groups. */
export async function signInThroughIssuer(page: Page, username: string, groups: string[]) {
  await page.goto(`${issuerService}/ui/`);
  await page.getByRole("button", { name: "Sign in with Test identity provider" }).click();
  // The test provider's own sign-in page, where a test chooses the user and the claims its token carries.
  await page.locator('input[name="username"]').fill(username);
  await page.locator('textarea[name="claims"]').fill(JSON.stringify({ aud: "glineage", groups }));
  await page.locator('input[type="submit"]').click();
  await expect(page.getByRole("banner")).toContainText(`Signed in as ${username}`);
}

/** Move within the interface without reloading, which would end the session held in memory. */
export async function visit(page: Page, path: string) {
  await page.evaluate((target) => {
    window.history.pushState(null, "", `/ui${target}`);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, path);
}
