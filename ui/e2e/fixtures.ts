import { test as base, expect, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

export const issuerService = required("GLINEAGE_ISSUER_UI");
export const localService = required("GLINEAGE_LOCAL_UI");

/** The records tools/interface_scenario.py seeded into the development service. */
export type Scenario = {
  reportEnd: string; lookbackSeconds: number; first: string; dormantFinding: string; lateReceipt: string;
  withdrawnReceipt: string; rejectedReceipt: string; agreements: Record<string, string>;
};
export const scenario: Scenario = JSON.parse(required("GLINEAGE_UI_SCENARIO"));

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

/** Sign in to the development service as one of its principals, by keyboard. */
export async function signInLocally(page: Page, subject: string) {
  await page.goto(`${localService}/ui/`);
  const button = page.getByRole("button", { name: `Sign in as ${subject}`, exact: true });
  await tabTo(page, button);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("banner")).toContainText(`Signed in as ${subject}`);
}

const tokens = new Map<string, string>();

/** Read the API as a development principal, for the figures the screens must equal. */
export async function readApi<T>(request: APIRequestContext, path: string, body?: unknown, subject = "reader"): Promise<T> {
  if (!tokens.has(subject)) {
    const signed = await request.post(`${localService}/api/v1/local-sign-in`, { data: { subject } });
    tokens.set(subject, (await signed.json()).token);
  }
  const headers = { Authorization: `Bearer ${tokens.get(subject)}` };
  const response = body === undefined
    ? await request.get(`${localService}${path}`, { headers })
    : await request.post(`${localService}${path}`, { headers, data: body });
  expect(response.ok(), `${path} returned ${response.status()}`).toBe(true);
  return response.json();
}

/** Press Tab until the target has the focus, as a keyboard user would. */
export async function tabTo(page: Page, target: Locator, limit = 120) {
  await expect(target).toBeVisible();
  for (let presses = 0; presses < limit; presses += 1) {
    if (await target.evaluate((element) => element === document.activeElement)) return;
    await page.keyboard.press("Tab");
  }
  throw new Error(`${limit} presses of Tab never reached ${target}`);
}

/** Choose an option of a select by typing its label, as a keyboard user can. A space would open the list, so only
 * the label's first word is typed, which must pick it out. */
export async function choose(page: Page, select: Locator, label: string) {
  await tabTo(page, select);
  // Chromium adds keys typed within a second to the same search, so a new choice waits for the last to lapse.
  await page.waitForTimeout(1100);
  await page.keyboard.type(label.split(" ")[0]);
  await expect(select.locator("option:checked")).toHaveText(label);
}

export async function heading(page: Page, text: string) {
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(text);
}

/** A finding code as the screens write it. */
export function words(code: string | null | undefined) {
  return code ? code.replaceAll("_", " ") : "none";
}
