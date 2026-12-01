import type { Page } from "@playwright/test";
import type { FindingRevision, Schemas } from "../src/api/client";
import { FINDING_CODES } from "../src/findings";
import {
  accessible, choose, expect, heading, localService, readApi, scenario, signInLocally, tabTo, test, visit, words,
} from "./fixtures";

type Report = Schemas["Report"];
type Row = Report["rows"][number];

const rowsSection = (page: Page) => page.locator('section[aria-labelledby="rows-heading"]');

/** The cells the overview shows for a row, from the API's own document. */
function cells(row: Row) {
  return [
    `${row.edge.providerId} → ${row.edge.consumerId}`,
    `${row.edge.dataset.namespace} / ${row.edge.dataset.name}`,
    words(row.primary),
    row.findingDetails?.find((detail) => detail.code === row.primary)?.reason ?? "",
    row.coverage.level,
    row.classification ? (row.classification.label ?? "unclassified") : "—",
  ];
}

async function expectRows(page: Page, rows: Row[]) {
  await expect(rowsSection(page)).toHaveAttribute("aria-busy", "false");
  const shown = rowsSection(page).locator("tbody tr");
  await expect(shown).toHaveCount(rows.length);
  for (const [index, row] of rows.entries()) await expect(shown.nth(index).locator("td")).toHaveText(cells(row));
}

/** Coverage and finding counts describe the whole report, whatever the filters show. */
async function expectWholeReport(page: Page, report: Report) {
  for (const group of ["endpoints", "edges"] as const) {
    const counts = report.coverage[group];
    await expect(page.locator(`tr[data-coverage="${group}"] td`)).toHaveText(
      [counts.total, counts.instrumented, counts.silent, counts.unobserved].map(String));
  }
  const counts = report.findingCounts!;
  const listed = FINDING_CODES.filter((code) => counts.byCode[code]);
  await expect(page.locator("tr[data-finding]")).toHaveCount(listed.length);
  for (const code of listed) {
    await expect(page.locator(`tr[data-finding="${code}"] td`)).toHaveText([String(counts.byPrimary[code]), String(counts.byCode[code])]);
  }
  await expect(page.getByText(`${counts.rows} rows and ${counts.agreementResults} agreement results. ${counts.withoutFinding} have no finding.`)).toBeVisible();
}

const datasetRow = (page: Page, name: string) => page.locator("tbody tr").filter({ hasText: ` / ${name}` });

test("AC-25: an issued report shows the API's figures, and its filters change the rows and leave coverage alone",
  async ({ page, request, policyViolations }) => {
    void policyViolations;
    const report = await readApi<Report>(request, `/api/v1/reports/${scenario.first}`);
    await signInLocally(page, "reader");
    await heading(page, "Reports");
    await tabTo(page, page.locator(`a[href="/ui/reports/${scenario.first}"]`));
    await page.keyboard.press("Enter");
    await heading(page, "Report");
    await expect(page.locator(".facts")).toContainText(scenario.first);
    await expectRows(page, report.rows);
    await expectWholeReport(page, report);
    await accessible(page);

    // The environment filter keeps the rows that touch the environment.
    await choose(page, page.getByLabel("Environment"), "staging");
    const staging = report.rows.filter((row) => [row.edge.providerEnvironment, row.edge.consumerEnvironment].includes("staging"));
    expect(staging.length).toBeGreaterThan(0);
    expect(staging.length).toBeLessThan(report.rows.length);
    await expectRows(page, staging);
    await expectWholeReport(page, report);

    // The finding filter is the API's own, so the rows equal the API's for it.
    await choose(page, page.getByLabel("Environment"), "All");
    await choose(page, page.getByRole("combobox", { name: "Finding" }), "drift");
    const drift = await readApi<Report>(request, `/api/v1/reports/${scenario.first}?finding=drift`);
    expect(drift.rows.length).toBeGreaterThan(0);
    expect(drift.rows.length).toBeLessThan(report.rows.length);
    await expectRows(page, drift.rows);
    await expectWholeReport(page, report);
    await accessible(page);
  });

test("AC-26: reissue after a withdrawal, then follow findings to their records and history",
  async ({ page, request, policyViolations }) => {
    void policyViolations;
    const first = await readApi<Report>(request, `/api/v1/reports/${scenario.first}`);
    await signInLocally(page, "issuer");

    // Reissue the first report's request, by keyboard.
    await tabTo(page, page.getByRole("link", { name: "Issue a report" }));
    await page.keyboard.press("Enter");
    await heading(page, "Issue a report");
    await accessible(page);
    await tabTo(page, page.getByLabel("Report end"));
    await page.keyboard.type(scenario.reportEnd);
    await tabTo(page, page.getByLabel("Lookback in seconds"));
    await page.keyboard.type(String(scenario.lookbackSeconds));
    await page.keyboard.press("Enter");
    await heading(page, "Report");
    const reissued = /\/ui\/reports\/([0-9a-f-]{36})$/.exec(page.url())![1];
    expect(reissued).not.toBe(scenario.first);
    const second = await readApi<Report>(request, `/api/v1/reports/${reissued}`);
    await expectRows(page, second.rows);
    await expect(datasetRow(page, "crm.contacts")).toHaveCount(0);

    // A finding's edge: its findings, interruptions and agreement.
    const customers = second.rows.find((row) => row.edge.dataset.name === "crm.customers")!;
    await tabTo(page, datasetRow(page, "crm.customers").getByRole("link"));
    await page.keyboard.press("Enter");
    await heading(page, "Edge and findings");
    await accessible(page);
    await expect(page.locator("li[data-finding]")).toHaveCount(customers.findingDetails!.length);
    for (const detail of customers.findingDetails!) {
      await expect(page.locator(`li[data-finding="${detail.code}"]`)).toContainText(`${words(detail.code)}: ${detail.reason}`);
    }
    const interruption = page.locator("tr[data-interruption]").getByRole("link");
    await expect(interruption).toHaveText(scenario.lateReceipt.slice(0, 8));
    await tabTo(page, interruption);
    await page.keyboard.press("Enter");
    await heading(page, "Evidence");
    await expect(page.getByLabel("Normalized evidence")).toContainText(scenario.lateReceipt);
    await accessible(page);
    await page.goBack();
    await heading(page, "Edge and findings");

    const agreement = scenario.agreements["crm.customers"];
    await tabTo(page, page.getByRole("link", { name: `${agreement} revision v1` }));
    await page.keyboard.press("Enter");
    await heading(page, "Agreement");
    const revision = page.locator('section[data-revision="v1"]');
    await expect(revision.getByRole("heading")).toHaveText("Revision v1: active");
    await expect(revision).toContainText("by provider");
    await accessible(page);

    // An observation and its evidence, on the settlement edge, with its volume check.
    await visit(page, `/reports/${reissued}`);
    await heading(page, "Report");
    const settlement = second.rows.find((row) => row.edge.dataset.name === "crm.settlement")!;
    await tabTo(page, datasetRow(page, "crm.settlement").getByRole("link"));
    await page.keyboard.press("Enter");
    await heading(page, "Edge and findings");
    const observation = settlement.observations![0];
    const receipt = observation.evidenceReceipts[0];
    const check = settlement.volumeChecks![0];
    await expect(page.locator('[data-check="drift"]')).toContainText(`Measured ${check.measured} rows, allowed 0 to 10`);
    await tabTo(page, page.getByRole("row", { name: new RegExp(observation.runId) }).getByRole("link", { name: receipt.slice(0, 8) }));
    await page.keyboard.press("Enter");
    await heading(page, "Evidence");
    await expect(page.getByLabel("Normalized evidence")).toContainText(receipt);

    // The first report's dormant finding was withdrawn by the reissue, and the first report stays as issued.
    const history = await readApi<FindingRevision[]>(request, `/api/v1/findings/${scenario.dormantFinding}`);
    expect(history.map((item) => [item.status, item.reportId])).toEqual([["issued", scenario.first], ["withdrawn", reissued]]);
    await visit(page, `/reports/${scenario.first}`);
    await heading(page, "Report");
    await tabTo(page, datasetRow(page, "crm.customers").getByRole("link"));
    await page.keyboard.press("Enter");
    await heading(page, "Edge and findings");
    await tabTo(page, page.locator('li[data-finding="dormant_agreement"]').getByRole("link", { name: "History of this finding" }));
    await page.keyboard.press("Enter");
    await heading(page, "Finding history");
    await accessible(page);
    await expect(page.locator("li[data-status]")).toHaveCount(2);
    await expect(page.locator('li[data-status="issued"]')).toContainText(`report ${scenario.first.slice(0, 8)}`);
    await expect(page.locator('li[data-status="withdrawn"]')).toContainText(`report ${reissued.slice(0, 8)}`);
    await tabTo(page, page.locator('li[data-status="issued"]').getByRole("link"));
    await page.keyboard.press("Enter");
    await heading(page, "Report");
    await expect(page.locator(".facts")).toContainText(`Issued${first.issuedAt}`);
    await expectRows(page, first.rows);
    await expect(datasetRow(page, "crm.customers").locator("td").nth(2)).toHaveText("dormant agreement");

    // An edge's address, opened afresh, keeps its query through sign-in.
    const edge = new URLSearchParams({ provider: "store://crm", consumer: "app://billing", namespace: "warehouse://demo",
      name: "crm.customers" });
    await page.goto(`${localService}/ui/reports/${scenario.first}/edge?${edge}`);
    await tabTo(page, page.getByRole("button", { name: "Sign in as reader", exact: true }));
    await page.keyboard.press("Enter");
    await heading(page, "Edge and findings");
    await expect(page.locator('li[data-finding="dormant_agreement"]')).toBeVisible();
  });
