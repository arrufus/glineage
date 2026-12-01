import type { APIRequestContext, Page } from "@playwright/test";
import type { Schemas } from "../src/api/client";
import {
  accessible, caseServices, conformanceCase, expect, expectRows, heading, readApi, short, signInLocally, tabTo, test, words,
} from "./fixtures";

type Report = Schemas["Report"];
type Row = Report["rows"][number];
type PreviewRequest = { reportEnd: string; environment?: string; lookbackSeconds?: number };

const path = (segments: string[]) => segments.map((item, index) => (item === "[]" || index === 0 ? item : `.${item}`)).join("");
const pins = (items: Schemas["ContractPin"][]) =>
  items.map((pin) => pin.version ?? `${pin.versionRange!.min} to ${pin.versionRange!.max}`).join(", ");

function previews(name: string): PreviewRequest[] {
  return conformanceCase(name).steps.filter((step) => step.op === "preview").map((step) => {
    const { reportEnd, environment, lookbackSeconds } = step.payload as PreviewRequest;
    return { reportEnd, ...(environment ? { environment } : {}), ...(lookbackSeconds ? { lookbackSeconds } : {}) };
  });
}

/** The case's own expectation for the preview, which the API must still give. */
function expected(name: string, reportEnd: string) {
  return conformanceCase(name).steps.find((step) => step.op === "preview" && step.expect.report?.T === reportEnd)!.expect.report!;
}

/** Open a preview through the report screen's form, by keyboard. */
async function openPreview(page: Page, request: PreviewRequest) {
  await tabTo(page, page.getByRole("navigation", { name: "Screens" }).getByRole("link", { name: "Reports" }));
  await page.keyboard.press("Enter");
  await heading(page, "Reports");
  await tabTo(page, page.getByLabel("Report end"));
  await page.keyboard.type(request.reportEnd);
  if (request.environment) {
    await tabTo(page, page.getByLabel("Environment"));
    await page.keyboard.type(request.environment);
  }
  if (request.lookbackSeconds) {
    await tabTo(page, page.getByLabel("Lookback in seconds"));
    await page.keyboard.type(String(request.lookbackSeconds));
  }
  await page.keyboard.press("Enter");
  await heading(page, "Report preview");
}

function contractName(check: Schemas["SchemaCheck"]) {
  if (check.contract) return `${check.contract.type} ${check.contract.id} ${check.contract.version}`;
  const range = check.contractRef.versionRange;
  return `${check.contractRef.type} ${check.contractRef.id} ${range ? `${range.min} to ${range.max}` : check.contractRef.version}`;
}

/** Edge detail shows the row's findings, checks, classification and claims as the API gives them. */
async function expectEdge(page: Page, row: Row) {
  await heading(page, "Edge and findings");
  await expect(page.locator("li[data-finding]")).toHaveCount(row.findingDetails?.length ?? 0);
  for (const detail of row.findingDetails ?? []) {
    await expect(page.locator(`li[data-finding="${detail.code}"]`)).toContainText(`${words(detail.code)}: ${detail.reason}`);
  }

  const schemaChecks = page.locator("article[data-schema-check]");
  await expect(schemaChecks).toHaveCount(row.schemaChecks?.length ?? 0);
  for (const [index, check] of (row.schemaChecks ?? []).entries()) {
    const shown = schemaChecks.nth(index);
    await expect(shown.getByRole("heading")).toHaveText(`${words(check.status)} at ${check.eventTime} against ${contractName(check)}`);
    const facts = [
      check.contract && `Contract compared${contractName(check)}, dataset ${check.contract.dataset} (${check.contract.join}), `
        + `adapter ${check.contract.adapter.name} ${check.contract.adapter.version} · ${short(check.contract.receiptId)}`,
      check.reasonCode && `Why unknown${words(check.reasonCode)}`,
      check.missing?.length && `Missing${check.missing.map(path).join(", ")}`,
      check.retyped?.length && `Retyped${check.retyped.map((item) => `${path(item.path)} ${item.expected} → ${item.observed}`).join("; ")}`,
      check.added?.length && `Added${check.added.map(path).join(", ")}`,
      check.schemaReceiptId && `Schema evidence${short(check.schemaReceiptId)}`,
    ];
    for (const fact of facts.filter((item): item is string => Boolean(item))) await expect(shown).toContainText(fact);
  }

  const attributeChecks = page.locator("article[data-attribute-check]");
  await expect(attributeChecks).toHaveCount(row.attributeChecks?.length ?? 0);
  const classified = new Map((row.attributeClassifications ?? []).map((item) => [item.name, item.classification]));
  for (const [index, check] of (row.attributeChecks ?? []).entries()) {
    const shown = attributeChecks.nth(index);
    await expect(shown.getByRole("heading")).toHaveText(
      `${check.status === "out_of_scope" ? "Outside the permitted list" : words(check.status)} at ${check.eventTime}`);
    if (check.outOfScope?.length) await expect(shown).toContainText(`Outside the list${check.outOfScope.join(", ")}`);
    if (check.reasonCode) await expect(shown).toContainText(`Why unknown${words(check.reasonCode)}`);
    await expect(shown.locator("tr[data-attribute]")).toHaveCount(check.attributes?.length ?? 0);
    for (const attribute of check.attributes ?? []) {
      await expect(shown.locator(`tr[data-attribute="${attribute.name}"] td`)).toHaveText([
        attribute.name,
        check.outOfScope?.includes(attribute.name) ? "no" : check.status === "unknown" ? "unknown" : "yes",
        classified.get(attribute.name) ?? "none given",
        attribute.transformations?.join(", ") || "none given",
        attribute.receipts?.length ? attribute.receipts.map(short).join(", ") : "none",
      ]);
    }
  }

  const classification = page.locator('section[aria-labelledby="classification-heading"]');
  const given = row.classification!;
  await expect(classification).toContainText(
    `Classification${given.label ? `${given.label}, rank ${given.rank}` : "unclassified"}`);
  await expect(classification).toContainText(`Source${given.source === "none" ? "none" : `the ${given.source}`}`);
  if (given.override) {
    await expect(classification).toContainText(
      `Overrideset by ${given.override.subject} at ${given.override.receivedAt}: ${given.override.reason}`);
  }
  for (const item of given.contracts ?? []) {
    await expect(classification).toContainText(`Contract ${item.type} ${item.id} ${item.version}${item.dataset} (${item.join}): `
      + `${item.label ?? "no label"}${item.properties?.length ? ` on ${item.properties.map(path).join(", ")}` : ""}`);
  }
  const claims = row.classificationClaims ?? [];
  await expect(page.locator("tr[data-claim]")).toHaveCount(claims.length);
  for (const [index, claim] of claims.entries()) {
    const check = claim.status === "matches" ? `Matches ${claim.classification}`
      : claim.status === "differs" ? `Differs: the dataset is classified ${claim.classification}`
        : "Can't be checked: the dataset is unclassified";
    await expect(page.locator("tr[data-claim]").nth(index).locator("td")).toHaveText(
      [claim.eventTime, claim.label, claim.source ?? "not given", check, short(claim.receiptId)]);
  }
}

/** Every preview a case makes, opened in the browser, with every row's edge detail. */
async function showCase(page: Page, request: APIRequestContext, name: string) {
  const service = caseServices[name];
  await signInLocally(page, "reader", service);
  const reports: Report[] = [];
  for (const asked of previews(name)) {
    const report = await readApi<Report>(request, "/api/v1/reports/preview", asked, "reader", service);
    // The API still gives what the case expects, so the screens show the case.
    expect(report.rows.map((row) => ({ edge: { providerId: row.edge.providerId, consumerId: row.edge.consumerId,
      dataset: row.edge.dataset }, primary: row.primary }))).toEqual(expected(name, asked.reportEnd).rows);
    await openPreview(page, asked);
    await expectRows(page, report.rows);
    await accessible(page);
    for (const [index, row] of report.rows.entries()) {
      const rows = page.locator('section[aria-labelledby="rows-heading"] tbody tr');
      await tabTo(page, rows.nth(index).getByRole("link"));
      await page.keyboard.press("Enter");
      await expectEdge(page, row);
      if (index === 0) await accessible(page);
      await page.goBack();
      await heading(page, "Report preview");
      await expectRows(page, report.rows);
    }
    reports.push(report);
  }
  return reports;
}

test("AC-17 in the browser: schema drift and unknown schemas, with each check's contract and evidence",
  async ({ page, request, policyViolations }) => {
    void policyViolations;
    const [drifted, unevidenced] = await showCase(page, request, "schema-drift");
    expect(drifted.rows[0].schemaChecks!.map((check) => check.status)).toContain("drift");
    expect(unevidenced.rows[0].schemaChecks!.map((check) => check.status)).toContain("unknown");
  });

test("AC-18 in the browser: attributes outside the permitted list, with their classifications",
  async ({ page, request, policyViolations }) => {
    void policyViolations;
    const reports = await showCase(page, request, "out-of-scope-attributes");
    const checks = reports.flatMap((report) => report.rows.flatMap((row) => row.attributeChecks ?? []));
    expect(checks.map((check) => check.status)).toContain("out_of_scope");
  });

test("AC-19 in the browser: rows rank by classification, a differing claim is flagged, and overrides keep their history",
  async ({ page, request, policyViolations }) => {
    void policyViolations;
    const service = caseServices.classification;
    const [report] = await showCase(page, request, "classification");
    await expect(page.getByTestId("classification-list")).toContainText(report.classificationScale!.labels.join(", "));
    await expect(page.getByTestId("off-list")).toHaveCount(0);
    const flagged = report.rows.findIndex((row) => row.classificationClaims?.some((claim) => claim.status === "differs"));
    expect(flagged).toBeGreaterThanOrEqual(0);
    const row = report.rows[flagged];

    const rows = page.locator('section[aria-labelledby="rows-heading"] tbody tr');
    await expect(rows.nth(flagged).locator("td").last()).toHaveText(`${row.classification!.label} · 1 claim differs`);
    await tabTo(page, rows.nth(flagged).getByRole("link"));
    await page.keyboard.press("Enter");
    await heading(page, "Edge and findings");
    await expect(page.locator('tr[data-claim="differs"] td.flag')).toBeVisible();
    await tabTo(page, page.getByRole("link", { name: "The dataset's classification and its overrides" }));
    await page.keyboard.press("Enter");
    await heading(page, "Classification");
    const read = await readApi<Schemas["ClassificationRead"]>(request, `/api/v1/classifications?${new URLSearchParams({
      providerId: row.edge.providerId, namespace: row.edge.dataset.namespace, name: row.edge.dataset.name })}`,
    undefined, "reader", service);
    await expect(page.locator("li[data-override]")).toHaveCount(read.overrides.length);
    for (const [index, item] of read.overrides.entries()) {
      await expect(page.locator("li[data-override]").nth(index)).toHaveText(
        `${item.receivedAt} by ${item.subject}: ${item.classification ?? "cleared"} · ${item.reason} · ${short(item.receiptId)}`);
    }
    await expect(page.getByTestId("classification-list")).toHaveText(`Lowest first: ${read.scale!.labels.join(", ")}. `
      + `Set by ${read.scale!.subject} at ${read.scale!.receivedAt}: ${read.scale!.reason}`);
    await accessible(page);
  });

test("AC-20 in the browser: who pins which contract version, agreeing with the report's version lag",
  async ({ page, request, policyViolations }) => {
    void policyViolations;
    const service = caseServices["contract-adoption"];
    const [report] = await showCase(page, request, "contract-adoption");
    const contracts = await readApi<{ items: { providerId: string; type: string; id: string; version: string }[] }>(
      request, "/api/v1/contracts", undefined, "reader", service);

    await tabTo(page, page.getByRole("link", { name: "Contracts" }));
    await page.keyboard.press("Enter");
    await heading(page, "Contracts");
    await expect(page.locator("tr[data-contract]")).toHaveCount(contracts.items.length);
    for (const item of contracts.items) await expect(page.locator(`tr[data-contract="${item.type} ${item.id} ${item.version}"]`)).toBeVisible();
    await accessible(page);

    const { providerId, type, id } = contracts.items[0];
    await tabTo(page, page.getByRole("link", { name: `${type} ${id}` }).first());
    await page.keyboard.press("Enter");
    await heading(page, "Contract adoption");
    const since = "2026-11-23T09:00:00Z";
    await tabTo(page, page.getByRole("textbox", { name: "At", exact: true }));
    await page.keyboard.type(report.reportEnd);
    await tabTo(page, page.getByRole("textbox", { name: "Changes since" }));
    await page.keyboard.type(since);
    await page.keyboard.press("Enter");
    const view = await readApi<Schemas["ContractAdoption"]>(request, `/api/v1/contracts/adoption?${new URLSearchParams({
      providerId, type, id, at: report.reportEnd, since })}`, undefined, "reader", service);
    await expect(page.locator(".facts")).toContainText(`At${view.at}, checkpoint ${view.checkpoint}`);
    await expect(page.locator(".facts")).toContainText(`Registered${view.registeredVersions.join(", ")}`);
    const consumers = page.locator("tr[data-consumer]");
    await expect(consumers).toHaveCount(view.consumers.length);
    for (const [index, item] of view.consumers.entries()) {
      const movement = item.movement;
      await expect(consumers.nth(index).locator("td")).toHaveText([
        item.consumerId, `${item.agreement.agreementId} ${item.agreement.revisionId}`, pins([item.pin]),
        item.registeredVersions.join(", ") || "none", item.status, item.versionLag ? "yes" : "no",
        `${movement.observations} observations${movement.latestEventTime ? `, latest ${movement.latestEventTime}` : ""}`
          + `${movement.claimedVersions.length ? `, claimed ${movement.claimedVersions.join(", ")}` : ""}`,
      ]);
    }
    const changes = page.locator("li[data-change]");
    await expect(changes).toHaveCount(view.changes.length);
    for (const [index, item] of view.changes.entries()) {
      const agreement = item.agreement ? ` (${item.agreement.agreementId} ${item.agreement.revisionId})` : "";
      const text = item.change === "superseded" ? `${item.version} superseded`
        : item.change === "amended" ? `${item.consumerId} moved from ${pins(item.previous!.pins)} to ${pins(item.pins!)}${agreement}`
          : `${item.consumerId} ${item.change} pinning ${pins(item.pins ?? [])}${agreement}`;
      await expect(changes.nth(index)).toContainText(`${item.at}: ${text}`);
    }
    await accessible(page);

    // The consumers shown as lagging are the agreements the report gives version lag.
    const lagging = view.consumers.filter((item) => item.versionLag).map((item) => item.agreement.agreementId).sort();
    expect(lagging.length).toBeGreaterThan(0);
    expect(report.rows.filter((row) => row.findings.includes("version_lag")).map((row) => row.activeAgreement!.agreementId).sort())
      .toEqual(lagging);
  });
