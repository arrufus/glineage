import type { APIRequestContext, Page } from "@playwright/test";
import type { FindingRevision, Schemas } from "../src/api/client";
import {
  accessible, demo, demoService, expect, expectRows, heading, readApi, short, signInLocally, tabTo, test, visit,
} from "./fixtures";

// The scenes of docs/stakeholder-demo.md, in order, on a service the quickstart's own seeding prepared. What the guide
// sends from the terminal, these tests send through the API as the same roles. What it shows in the browser, they open
// in the browser, by keyboard.

type Report = Schemas["Report"];
const service = demoService;
const PIPELINE = { namespace: "glineage-quickstart", name: "billing" };
const RUN_SCHEMA = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/RunEvent";

const stamp = (minutesAgo: number) => new Date(Date.now() - minutesAgo * 60_000).toISOString().replace(/\.\d+Z$/, "Z");
const rowOf = (report: Report, dataset: string) => report.rows.find((row) => row.edge.dataset.name === dataset)!;
const datasetRow = (page: Page, dataset: string) =>
  page.locator('section[aria-labelledby="rows-heading"] tbody tr').filter({ hasText: ` / ${dataset}` });

/** Send what a terminal script sends, as one of the quickstart's roles. */
async function send<T = Record<string, unknown>>(request: APIRequestContext, role: string, path: string, body: unknown) {
  return readApi<T & { receiptId: string; checkpoint: number }>(request, path, body, role, service);
}

/** Wait until projection reaches a checkpoint, as the guide's caught_up helper does. */
async function caughtUp(request: APIRequestContext, checkpoint: number) {
  await expect.poll(async () => (await readApi<{ status?: string }>(request, "/api/v1/reports/preview",
    { minCheckpoint: checkpoint }, "reader", service)).status, { timeout: 30_000 }).not.toBe("pending");
}

const read = (request: APIRequestContext, path: string) => readApi<Report>(request, path, undefined, "reader", service);

async function bearer(request: APIRequestContext, role: string) {
  const signed = await request.post(`${service}/api/v1/local-sign-in`, { data: { subject: role } });
  return { Authorization: `Bearer ${(await signed.json()).token}` };
}

/** Issue a report through the browser as the issuer, which can issue but not read, and return its ID. */
async function issue(page: Page, reportEnd: string) {
  await signInLocally(page, "issuer", service);
  await heading(page, "Issue a report");
  await tabTo(page, page.getByLabel("Report end"));
  await page.keyboard.type(reportEnd);
  await page.keyboard.press("Enter");
  const status = page.getByRole("status");
  await expect(status).toContainText("Your grants don't include reading reports");
  return /Issued report ([0-9a-f-]{36})/.exec((await status.textContent())!)![1];
}

async function openEdge(page: Page, dataset: string) {
  await tabTo(page, datasetRow(page, dataset).getByRole("link"));
  await page.keyboard.press("Enter");
  await heading(page, "Edge and findings");
}

async function openHistory(page: Page, code: string) {
  await tabTo(page, page.locator(`li[data-finding="${code}"]`).getByRole("link", { name: "History of this finding" }));
  await page.keyboard.press("Enter");
  await heading(page, "Finding history");
}

test.describe.serial("The stakeholder demonstration in the browser", () => {
  let sample: Report;
  let finish: Record<string, unknown>;
  let complete: { receiptId: string; checkpoint: number };
  let reportEnd: string;

  test("Scene 1: the sample report tells governed, dormant and unverified apart", async ({ page, request, policyViolations }) => {
    void policyViolations;
    sample = await read(request, `/api/v1/reports/${demo.sample}`);
    expect(Object.fromEntries(sample.rows.map((row) => [row.edge.dataset.name, row.primary]))).toEqual({
      "crm.customers": "governed_flow", "crm.invoices": "unverified_agreement", "crm.renewals": "dormant_agreement" });

    await signInLocally(page, "reader", service);
    await tabTo(page, page.locator(`a[href="/ui/reports/${demo.sample}"]`));
    await page.keyboard.press("Enter");
    await heading(page, "Report");
    await expectRows(page, sample.rows);
    await expect(page.getByText("Low edge coverage.")).toBeVisible();
    const edges = sample.coverage.edges;
    expect([edges.total, edges.instrumented]).toEqual([3, 1]);
    await expect(page.locator('tr[data-coverage="edges"] td')).toHaveText(
      [edges.total, edges.instrumented, edges.silent, edges.unobserved].map(String));
    await accessible(page);

    const renewals = rowOf(sample, "crm.renewals").coverage;
    await openEdge(page, "crm.renewals");
    await expect(page.locator('section[aria-labelledby="coverage-detail"]')).toContainText(`Complete through${renewals.through}`);
    await expect(page.locator('section[aria-labelledby="coverage-detail"]')).toContainText(
      `Pending${renewals.pending!.start} to ${renewals.pending!.end}`);
    await page.goBack();
    await heading(page, "Report");
    await tabTo(page, page.getByRole("link", { name: "Show this report as a graph" }));
    await page.keyboard.press("Enter");
    await heading(page, "Report graph");
    await expect(page.getByTestId("graph-summary")).toContainText("2 endpoints and 3 edges, drawn as 1 line");
    await accessible(page);
  });

  test("Scene 2: a repaired gap turns unverified into dormant, and the sample report stays as issued",
    async ({ page, request, policyViolations }) => {
      void policyViolations;
      // Terminal: the monitor records a repair that references the gap.
      const gap = rowOf(sample, "crm.invoices").coverage.interruptions![0].receiptId;
      const repair = await send(request, "monitor", "/api/v1/coverage/commands", {
        commandId: "demo-invoices-repair", kind: "repair", scopeId: "crm.invoices", supersedesReceiptId: gap,
        reason: "The source re-sent the missing hour" });
      await caughtUp(request, repair.checkpoint);

      // Browser: the issuer reissues the same report end, and a reader opens both reports.
      const repaired = await issue(page, sample.reportEnd);
      await signInLocally(page, "reader", service);
      await tabTo(page, page.locator(`a[href="/ui/reports/${repaired}"]`));
      await page.keyboard.press("Enter");
      await heading(page, "Report");
      const reissued = await read(request, `/api/v1/reports/${repaired}`);
      await expectRows(page, reissued.rows);
      await expect(datasetRow(page, "crm.invoices").locator("td").nth(2)).toHaveText("dormant agreement");
      await expect(page.locator('tr[data-coverage="edges"] td').nth(1)).toHaveText("2");

      await visit(page, `/reports/${demo.sample}`);
      await heading(page, "Report");
      await expect(datasetRow(page, "crm.invoices").locator("td").nth(2)).toHaveText("unverified agreement");
      await openEdge(page, "crm.invoices");
      await openHistory(page, "unverified_agreement");
      await expect(page.locator('li[data-status="issued"]')).toContainText(`report ${short(demo.sample)}`);
      await expect(page.locator('li[data-status="withdrawn"]')).toContainText(`report ${short(repaired)}`);
      await accessible(page);
    });

  test("Scene 3: an ordinary pipeline run becomes evidence of an undeclared flow", async ({ page, request, policyViolations }) => {
    void policyViolations;
    // Terminal: the pipeline's START, then its COMPLETE sent four times, as retries would.
    const runId = crypto.randomUUID();
    const event = (eventType: string, minutesAgo: number, inputs: unknown[]) => ({
      eventType, eventTime: stamp(minutesAgo), producer: "https://example.org/billing-pipeline", schemaURL: RUN_SCHEMA,
      run: { runId }, job: PIPELINE, inputs, outputs: [] });
    await send(request, "producer", "/api/v1/lineage", event("START", 30, [{ namespace: "warehouse://quickstart", name: "crm.payments" }]));
    finish = event("COMPLETE", 25, []);
    const receipts = [];
    for (let attempt = 0; attempt < 4; attempt += 1) receipts.push(await send(request, "producer", "/api/v1/lineage", finish));
    // A retry returns the first receipt and records nothing new.
    expect(new Set(receipts.map((receipt) => receipt.receiptId)).size).toBe(1);
    complete = receipts[0];
    await caughtUp(request, complete.checkpoint);
    // The pipeline's credential can't read the graph.
    expect((await request.get(`${service}/api/v1/edges`, { headers: await bearer(request, "producer") })).status()).toBe(403);

    // Browser: a preview shows the undeclared flow, traced to the run.
    await signInLocally(page, "reader", service);
    await heading(page, "Reports");
    await tabTo(page, page.getByRole("button", { name: "Preview" }));
    await page.keyboard.press("Enter");
    await heading(page, "Report preview");
    await expect(datasetRow(page, "crm.payments").locator("td").nth(2)).toHaveText("undeclared flow");
    await openEdge(page, "crm.payments");
    await expect(page.getByRole("row", { name: new RegExp(runId) })).toBeVisible();
    await accessible(page);

    // Browser: the pipeline's own sign-in shows nothing to read.
    await signInLocally(page, "producer", service);
    await heading(page, "Nothing to show");
  });

  test("Scene 4: an agreement recorded after the fact turns the flow governed, and both reports remain",
    async ({ page, request, policyViolations }) => {
      void policyViolations;
      reportEnd = stamp(0);
      const first = await issue(page, reportEnd);

      // Terminal: the steward records the agreement, backdated before the run, and retries the activation.
      const effective = stamp(40);
      await send(request, "steward", "/api/v1/registry/commands", { version: 1, commandId: "demo-payments-propose",
        kind: "propose_agreement", data: { agreementId: "crm-payments", revisionId: "v1", purpose: "Payment reconciliation",
          providerId: "store://quickstart-crm", consumerId: "app://quickstart-billing",
          selectors: [{ namespace: "warehouse://quickstart", name: "crm.payments" }], validFrom: effective } });
      const activation = { version: 1, commandId: "demo-payments-activate", kind: "activate_agreement",
        data: { agreementId: "crm-payments", revisionId: "v1", effectiveAt: effective } };
      const activated = await send(request, "steward", "/api/v1/registry/commands", activation);
      expect((await send(request, "steward", "/api/v1/registry/commands", activation)).receiptId).toBe(activated.receiptId);
      await caughtUp(request, activated.checkpoint);

      const second = await issue(page, reportEnd);
      await signInLocally(page, "reader", service);
      await visit(page, `/reports/${second}`);
      await heading(page, "Report");
      await expect(datasetRow(page, "crm.payments").locator("td").nth(2)).toHaveText("governed flow");
      await tabTo(page, page.getByRole("link", { name: "Other reports for this report end" }));
      await page.keyboard.press("Enter");
      await heading(page, "Reports");
      await expect(page.locator("tbody tr")).toHaveCount(2);
      await tabTo(page, page.locator(`a[href="/ui/reports/${first}"]`));
      await page.keyboard.press("Enter");
      await heading(page, "Report");
      await expect(datasetRow(page, "crm.payments").locator("td").nth(2)).toHaveText("undeclared flow");
      await openEdge(page, "crm.payments");
      const undeclared = rowOf(await read(request, `/api/v1/reports/${first}`), "crm.payments").findingDetails![0].id!;
      const history = await readApi<FindingRevision[]>(request, `/api/v1/findings/${undeclared}`, undefined, "reader", service);
      expect(history.map((item) => [item.status, item.reportId])).toEqual([["issued", first], ["withdrawn", second]]);
      await openHistory(page, "undeclared_flow");
      await expect(page.locator('li[data-status="withdrawn"]')).toContainText(`report ${short(second)}`);

      // Browser: the agreement shows who proposed and activated it, and the backdated effective time.
      await tabTo(page, page.getByRole("link", { name: "Agreements" }));
      await page.keyboard.press("Enter");
      await tabTo(page, page.getByRole("link", { name: "crm-payments", exact: true }));
      await page.keyboard.press("Enter");
      await heading(page, "Agreement");
      const revision = page.locator('section[data-revision="v1"]');
      await expect(revision).toContainText("by steward");
      await expect(revision).toContainText(`Activatedeffective ${effective}, by steward`);
      await accessible(page);
    });

  test("Scene 5: operating it, with status, a quarantined submission, raw retention and a rebuild",
    async ({ page, request, policyViolations }) => {
      void policyViolations;
      // Browser: the operator's status, as the API gives it.
      const status = await readApi<Schemas["OperatorStatus"]>(request, "/api/v1/operator/status", undefined, "operator", service);
      await signInLocally(page, "operator", service);
      await heading(page, "Operations");
      await expect(page.locator(".facts")).toContainText(`Ingest${status.ingest.accepted} accepted, ${status.ingest.rejected} rejected`);
      await expect(page.locator("tr[data-scope]")).toHaveCount(status.monitoring.length);
      await accessible(page);

      // Terminal: a broken submission. Browser: the maintainer finds it by its receipt.
      const broken = await request.post(`${service}/api/v1/lineage`, {
        headers: { ...await bearer(request, "producer"), "Content-Type": "application/json" }, data: '{"eventType": "COMPLETE"' });
      const rejected = await broken.json();
      expect(rejected.code).toBe("malformed_event");
      await signInLocally(page, "maintainer", service);
      await heading(page, "Diagnostics");
      await tabTo(page, page.getByLabel("Receipt ID"));
      await page.keyboard.type(rejected.receiptId);
      await page.keyboard.press("Enter");
      const diagnostic = page.getByLabel("Diagnostic and raw payload");
      await expect(diagnostic).toContainText("malformed_event");
      await expect(diagnostic).toContainText("rawPayload");
      await accessible(page);

      // Browser: the run's evidence keeps its original until raw retention removes it.
      await signInLocally(page, "reader", service);
      await visit(page, `/evidence/${complete.receiptId}`);
      await heading(page, "Evidence");
      await expect(page.getByLabel("Normalized evidence")).toContainText('"original"');
      const reduced = await send<{ removed: number }>(request, "maintainer",
        `/api/v1/operator/evidence/reduce-raw?before=${encodeURIComponent(new Date(Date.now() + 60_000).toISOString())}`, {});
      expect(reduced.removed).toBeGreaterThan(0);
      await visit(page, "/reports");
      await visit(page, `/evidence/${complete.receiptId}`);
      await heading(page, "Evidence");
      await expect(page.getByLabel("Normalized evidence")).toContainText('"normalized"');
      await expect(page.getByLabel("Normalized evidence")).not.toContainText('"original"');

      // Terminal: a retry is still recognised, and a rebuild reproduces the live graph.
      expect((await send(request, "producer", "/api/v1/lineage", finish)).receiptId).toBe(complete.receiptId);
      const rebuilt = await send<{ matchesActive: boolean }>(request, "maintainer", "/api/v1/operator/projection/rebuild", {});
      expect(rebuilt.matchesActive).toBe(true);
    });
});
