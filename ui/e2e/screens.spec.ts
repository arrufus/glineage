import type { Schemas } from "../src/api/client";
import {
  accessible, choose, expect, heading, readApi, scenario, signInLocally, tabTo, test, words,
} from "./fixtures";

type Report = Schemas["Report"];
type AgreementPage = { items: { agreementId: string; status: string; providerId: string; consumerId: string }[];
  cursor?: string };

test("Agreements list their status a page at a time and open to their revisions", async ({ page, request, policyViolations }) => {
  void policyViolations;
  const first = await readApi<AgreementPage>(request, "/api/v1/agreements");
  expect(first.cursor).toBeTruthy();
  const second = await readApi<AgreementPage>(request, `/api/v1/agreements?cursor=${encodeURIComponent(first.cursor!)}`);
  await signInLocally(page, "reader");
  await tabTo(page, page.getByRole("link", { name: "Agreements" }));
  await page.keyboard.press("Enter");
  await heading(page, "Agreements");
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(first.items.length);
  await expect(page.getByText(`${first.items.length} agreements shown, and there are more.`)).toBeVisible();
  await accessible(page);
  await tabTo(page, page.getByRole("button", { name: "Show more agreements" }));
  await page.keyboard.press("Enter");
  const listed = [...first.items, ...second.items];
  await expect(rows).toHaveCount(listed.length);
  await expect(page.getByText(`${listed.length} agreements shown.`)).toBeVisible();
  for (const [index, item] of listed.entries()) {
    await expect(rows.nth(index).locator("td").nth(0)).toHaveText(item.agreementId);
    await expect(rows.nth(index).locator("td").nth(2)).toHaveText(item.status);
  }
  await choose(page, page.getByLabel("Status"), "suspended");
  await expect(page.getByText("No agreement matches.")).toBeVisible();
  await choose(page, page.getByLabel("Status"), "active");
  await expect(rows).toHaveCount(listed.filter((item) => item.status === "active").length);

  const agreement = scenario.agreements["crm.settlement"];
  await tabTo(page, page.getByRole("link", { name: agreement, exact: true }));
  await page.keyboard.press("Enter");
  await heading(page, "Agreement");
  await expect(page.locator('section[data-revision="v1"]')).toContainText("Bill from CRM settlement");
  await accessible(page);
});

test("A preview shows the API's figures for the same request, and is marked as not issued",
  async ({ page, request, policyViolations }) => {
    void policyViolations;
    await signInLocally(page, "reader");
    await heading(page, "Reports");
    await accessible(page);
    await tabTo(page, page.getByLabel("Report end"));
    await page.keyboard.type(scenario.reportEnd);
    await tabTo(page, page.getByLabel("Lookback in seconds"));
    await page.keyboard.type(String(scenario.lookbackSeconds));
    await page.keyboard.press("Enter");
    await heading(page, "Report preview");
    await expect(page.locator(".facts")).toContainText("Preview, not issued");
    const preview = await readApi<Report>(request, "/api/v1/reports/preview",
      { reportEnd: scenario.reportEnd, lookbackSeconds: scenario.lookbackSeconds });
    const shown = page.locator('section[aria-labelledby="rows-heading"] tbody tr');
    await expect(shown).toHaveCount(preview.rows.length);
    for (const [index, row] of preview.rows.entries()) {
      await expect(shown.nth(index).locator("td").nth(2)).toHaveText(words(row.primary));
    }
    await accessible(page);

    await tabTo(page, shown.filter({ hasText: "crm.invoices" }).getByRole("link"));
    await page.keyboard.press("Enter");
    await heading(page, "Edge and findings");
    await expect(page.locator('li[data-finding="unverified_agreement"]')).toBeVisible();
    await accessible(page);
  });

test("The graph screen draws a preview of the default environment", async ({ page, policyViolations }) => {
  void policyViolations;
  await signInLocally(page, "reader");
  await tabTo(page, page.getByRole("link", { name: "Graph", exact: true }));
  await page.keyboard.press("Enter");
  await heading(page, "Graph");
  await expect(page.getByTestId("graph-summary")).toContainText("The whole environment:");
  await accessible(page);
});

test("Operations shows the service's status as the API gives it", async ({ page, request, policyViolations }) => {
  void policyViolations;
  const status = await readApi<Schemas["OperatorStatus"]>(request, "/api/v1/operator/status", undefined, "watcher");
  await signInLocally(page, "watcher");
  await heading(page, "Operations");
  await expect(page.locator(".facts")).toContainText(`Version${status.version}`);
  await expect(page.locator(".facts")).toContainText(
    `Ingest${status.ingest.accepted} accepted, ${status.ingest.rejected} rejected`);
  await expect(page.locator("tr[data-scope]")).toHaveCount(status.monitoring.length);
  for (const item of status.monitoring) {
    const invalidations = Object.entries(item.invalidations).map(([code, count]) => `${count} ${words(code)}`).join(", ") || "none";
    await expect(page.locator(`tr[data-scope="${item.scopeId}"] td`)).toHaveText(
      [item.scopeId, item.sourceId, item.endpointId, item.status, item.level, item.latestSignal ?? "none", invalidations]);
  }
  // The late delivery to billing contradicted the customers checkpoint.
  await expect(page.locator('tr[data-scope="crm.customers"]')).toContainText("1 late delivery");
  await accessible(page);
});

test("Diagnostics finds a rejected submission by its receipt", async ({ page, policyViolations }) => {
  void policyViolations;
  await signInLocally(page, "watcher");
  await tabTo(page, page.getByRole("link", { name: "Diagnostics" }));
  await page.keyboard.press("Enter");
  await heading(page, "Diagnostics");
  await tabTo(page, page.getByLabel("Receipt ID"));
  await page.keyboard.type(scenario.rejectedReceipt);
  await page.keyboard.press("Enter");
  const document = page.getByLabel("Diagnostic and raw payload");
  await expect(document).toContainText(scenario.rejectedReceipt);
  await expect(document).toContainText("rawPayload");
  await accessible(page);
});
