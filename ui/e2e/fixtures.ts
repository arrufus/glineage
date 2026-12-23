import { appendFileSync, readFileSync } from "node:fs";
import { test as base, expect, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";
import type { Schemas } from "../src/api/client";

export const issuerService = required("GLINEAGE_ISSUER_UI");
export const localService = required("GLINEAGE_LOCAL_UI");

/** The records tools/interface_scenario.py seeded into the development service. */
export type Scenario = {
  reportEnd: string; lookbackSeconds: number; first: string; dormantFinding: string; lateReceipt: string;
  withdrawnReceipt: string; rejectedReceipt: string; agreements: Record<string, string>;
};
export const scenario: Scenario = JSON.parse(required("GLINEAGE_UI_SCENARIO"));

/** A service of its own for the M13 stewards' writes, with an active agreement and an issued report's undeclared flow. */
export const stewardService = required("GLINEAGE_STEWARD_UI");
export const stewardship: { report: string; reportEnd: string; agreement: string;
  flow: { provider: string; consumer: string; namespace: string; name: string };
  contract: { providerId: string; type: string; id: string }; dataset: { providerId: string; namespace: string; name: string };
  sourceId: string; discovered: string } = JSON.parse(required("GLINEAGE_STEWARD"));

/** A service of its own for the M14 registers: who reads the CRM customer table, what crosses the boundary, two versions
 * of the CRM's contract, and an issued report. */
export const registersService = required("GLINEAGE_REGISTERS_UI");
export type Dataset = { namespace: string; name: string };
export const registers: { report: string; reportEnd: string; dataset: Dataset & { providerId: string };
  contract: { providerId: string; type: string; id: string; fromVersion: string; toVersion: string };
  agreement: string; billing: string; marketing: string; gateway: string; landing: string; feed: Dataset;
  relays: string[]; analytics: string; archive: string;
  // M16's harvested consumer, the scope that attests it, and the hours harvested.
  dashboard: string; harvestScope: string; harvestedFrom: string; harvestedThrough: string } =
  JSON.parse(required("GLINEAGE_REGISTERS"));

/** A service of its own for M15: the example policy, an hourly schedule whose 12:00 run was missed and whose 13:00 run
 * was late, a report issued by hand, the schedules' webhook deliveries, and a weekly schedule not yet started. */
export const policiesService = required("GLINEAGE_POLICIES_UI");
export const policies: { policy: string; schedule: string; later: string; passing: string; scheduled: string;
  byHand: string; received: { deliveryId: string; runAt: string; signed: boolean }[];
  preview: { reportEnd: string; environment: string; lookbackSeconds: string } } =
  JSON.parse(required("GLINEAGE_POLICIES"));

/** A service seeded as the quickstart seeds itself, with the sample report the demonstration starts from. */
export const demoService = required("GLINEAGE_DEMO_UI");
export const demo: { sample: string } = JSON.parse(required("GLINEAGE_DEMO"));

/** A service holding the local reference workload, and the pilot's report budget the graph must open within. */
export const referenceService = required("GLINEAGE_REFERENCE_UI");
export const reference: { environments: string[]; budgetMilliseconds: number } = JSON.parse(required("GLINEAGE_REFERENCE"));

/** The development services that each replayed one M8 or M9 conformance case. */
export const caseServices: Record<string, string> = JSON.parse(required("GLINEAGE_CASES_UI"));

export type CaseStep = { at: string; op: string; actor: string; payload: Record<string, unknown>;
  expect: { status: number; checkpoint: number; report?: { T: string; K: number; rows: { edge: Schemas["Edge"]; primary: string | null }[] } } };
export function conformanceCase(name: string): { id: string; steps: CaseStep[] } {
  return JSON.parse(readFileSync(new URL(`../../conformance/${name}.case.json`, import.meta.url), "utf-8"));
}

function required(name: string) {
  const value = process.env[name];
  if (!value) throw new Error(`Set ${name}. tools/interface_tests.py sets it when it starts the services.`);
  return value;
}

/** Every page must keep to the Content Security Policy, so a refused script or style fails the test. Every API exchange a
 * page makes is recorded, and the runner checks each one against the OpenAPI contract after the tests. */
export const test = base.extend<{ policyViolations: string[]; apiExchanges: void }>({
  apiExchanges: [async ({ page }, use) => {
    const log = process.env.GLINEAGE_API_LOG;
    const recording: Promise<void>[] = [];
    if (log) {
      page.on("response", (response) => {
        const url = new URL(response.url());
        if (!url.pathname.startsWith("/api/v1/")) return;
        const request = response.request();
        recording.push((async () => {
          let sent: unknown = null;
          let body: unknown = null;
          try {
            sent = request.postDataJSON();
          } catch {
            sent = request.postData();
          }
          try {
            body = await response.json();
          } catch {
            body = null;
          }
          appendFileSync(log, `${JSON.stringify({ method: request.method(), path: url.pathname,
            query: [...url.searchParams.entries()], status: response.status(), request: sent, body })}\n`);
        })());
      });
    }
    await use();
    await Promise.all(recording);
  }, { auto: true }],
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
  await completeIssuerSignIn(page, username, groups);
}

/** From the sign-in page, sign in through the test identity provider and come back signed in. */
export async function completeIssuerSignIn(page: Page, username: string, groups: string[]) {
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

/** Sign in to a development service as one of its principals, by keyboard. */
export async function signInLocally(page: Page, subject: string, service = localService) {
  await page.goto(`${service}/ui/`);
  const button = page.getByRole("button", { name: `Sign in as ${subject}`, exact: true });
  await tabTo(page, button);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("banner")).toContainText(`Signed in as ${subject}`);
}

const tokens = new Map<string, string>();

/** Read the API as a development principal, for the figures the screens must equal. */
export async function readApi<T>(request: APIRequestContext, path: string, body?: unknown, subject = "reader",
  service = localService): Promise<T> {
  const key = `${service} ${subject}`;
  if (!tokens.has(key)) {
    const signed = await request.post(`${service}/api/v1/local-sign-in`, { data: { subject } });
    tokens.set(key, (await signed.json()).token);
  }
  const headers = { Authorization: `Bearer ${tokens.get(key)}` };
  const response = body === undefined
    ? await request.get(`${service}${path}`, { headers })
    : await request.post(`${service}${path}`, { headers, data: body });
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

type Row = Schemas["Report"]["rows"][number];

/** The cells a report's row table shows for a row, from the API's own document. */
export function rowCells(row: Row) {
  const claims = row.classificationClaims ?? [];
  const differ = claims.filter((claim) => claim.status === "differs").length;
  const unverifiable = claims.filter((claim) => claim.status === "unverifiable").length;
  const classification = [
    row.classification ? (row.classification.label ?? "unclassified") : "—",
    ...(differ ? [`${differ} ${differ === 1 ? "claim differs" : "claims differ"}`] : []),
    ...(unverifiable ? [`${unverifiable} ${unverifiable === 1 ? "claim" : "claims"} can't be checked`] : []),
  ].join(" · ");
  return [
    `${row.edge.providerId} → ${row.edge.consumerId}`,
    `${row.edge.dataset.namespace} / ${row.edge.dataset.name}`,
    words(row.primary),
    row.findingDetails?.find((detail) => detail.code === row.primary)?.reason ?? "",
    row.coverage.level,
    classification,
  ];
}

/** The report's rows as the overview shows them, once any read for a filter has finished. */
export async function expectRows(page: Page, rows: Row[]) {
  const section = page.locator('section[aria-labelledby="rows-heading"]');
  await expect(section).toHaveAttribute("aria-busy", "false");
  const shown = section.locator("tbody tr");
  await expect(shown).toHaveCount(rows.length);
  for (const [index, row] of rows.entries()) await expect(shown.nth(index).locator("td")).toHaveText(rowCells(row));
}

/** A receipt as the screens link it: the first eight characters of its ID. */
export function short(id: string) {
  return id.slice(0, 8);
}
