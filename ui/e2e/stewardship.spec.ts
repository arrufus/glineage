import { appendFileSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { crc32 } from "node:zlib";
import type { APIRequestContext, Locator, Page, Response } from "@playwright/test";
import type { Schemas } from "../src/api/client";
import { accessible, choose, expect, heading, signInLocally, stewardService, stewardship, tabTo, test, visit } from "./fixtures";

type Command = { version: 1; commandId: string; kind: string; data: Record<string, unknown> };

const datasetRow = (page: Page, name: string) =>
  page.locator('section[aria-labelledby="rows-heading"] tbody tr').filter({ hasText: ` / ${name}` });

/** A time as the registry writes it, to the second. */
const instant = (at: Date) => at.toISOString().replace(/\.\d{3}Z$/, "Z");

const tokens = new Map<string, string>();

/** Call the stewardship service's API as one of its principals, and return the status with the body. */
async function call(request: APIRequestContext, subject: string, path: string, body?: unknown) {
  if (!tokens.has(subject)) {
    const signed = await request.post(`${stewardService}/api/v1/local-sign-in`, { data: { subject } });
    tokens.set(subject, (await signed.json()).token);
  }
  const headers = { Authorization: `Bearer ${tokens.get(subject)}` };
  const response = body === undefined ? await request.get(`${stewardService}${path}`, { headers })
    : await request.post(`${stewardService}${path}`, { headers, data: body });
  return { status: response.status(), body: await response.json() };
}

async function press(page: Page, target: Locator) {
  await tabTo(page, target);
  await page.keyboard.press("Enter");
}

/** Replace a field's text by keyboard. */
async function typeInto(page: Page, field: Locator, text: string) {
  await tabTo(page, field);
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.press("Backspace");
  if (text) await page.keyboard.type(text);
}

const downloads = process.env.GLINEAGE_DOWNLOADS;

/** Keep a sent file and its receipt, when tools/check_m13.py asks, so it can replay the file through the CLI as the
 * principal who sent it. */
async function keep(page: Page, name: string, text: string, receiptId: string) {
  if (!downloads) return;
  const subject = (await page.getByRole("banner").textContent())!.match(/Signed in as ([^\s,]+)/)![1];
  mkdirSync(join(downloads, subject), { recursive: true });
  writeFileSync(join(downloads, subject, name), text);
  appendFileSync(join(downloads, "receipts.jsonl"), `${JSON.stringify({ subject, file: name, receiptId })}\n`);
}

const sending = (item: { method(): string; url(): string }) => item.method() === "POST"
  && new URL(item.url()).pathname === "/api/v1/registry/commands";

/** Check a write's form, and return its one outcome once the check accepts it. */
async function check(page: Page, form: Locator, kind: string) {
  await press(page, form.getByRole("button", { name: "Check" }));
  await expect(form.getByRole("status")).toHaveText("Checked. Nothing was recorded.");
  const outcome = form.locator("li[data-outcome]");
  await expect(outcome).toHaveCount(1);
  await expect(outcome).toHaveAttribute("data-outcome", "accepted");
  await expect(outcome).toHaveAttribute("data-kind", kind);
  await accessible(page);
  return outcome;
}

/** Download the checked command's file, then send it, and return the file once it equals the document sent. */
async function downloadAndSend(page: Page, form: Locator, kind: string): Promise<Command> {
  const link = form.locator("[data-command-file] a");
  await tabTo(page, link);
  const [download] = await Promise.all([page.waitForEvent("download"), page.keyboard.press("Enter")]);
  // Named as the CLI's --save names its files: the time to the microsecond, the position and the command ID.
  expect(download.suggestedFilename()).toMatch(new RegExp(`^\\d{8}T\\d{12}Z-01-cli-${kind}-[0-9a-f]{24}\\.json$`));
  const text = readFileSync(await download.path(), "utf-8");

  const responding = page.waitForResponse((item) => sending(item.request()));
  await press(page, form.getByRole("button", { name: "Send" }));
  const response = await responding;
  const sent = response.request().postData()!;
  expect(sent).toBe(JSON.stringify(JSON.parse(text)));
  expect(text).toBe(`${JSON.stringify(JSON.parse(sent), null, 2)}\n`);
  await expect(page.getByRole("heading", { name: "Sent" })).toBeFocused();
  // The receipt offers the same file.
  await expect(page.locator("section.sent [data-command-file]")).toHaveAttribute("data-command-file", download.suggestedFilename());
  await keep(page, download.suggestedFilename(), text, (await response.json()).receiptId);
  return JSON.parse(text);
}

/** The files of a stored ZIP, each checked against its CRC. */
function unzip(bytes: Buffer) {
  const files: { name: string; text: string }[] = [];
  let at = 0;
  while (bytes.readUInt32LE(at) === 0x04034b50) {
    const [method, crc, size] = [bytes.readUInt16LE(at + 8), bytes.readUInt32LE(at + 14), bytes.readUInt32LE(at + 18)];
    const [nameLength, extra] = [bytes.readUInt16LE(at + 26), bytes.readUInt16LE(at + 28)];
    const start = at + 30 + nameLength + extra;
    const data = bytes.subarray(start, start + size);
    expect([method, crc32(data)]).toEqual([0, crc]);
    files.push({ name: bytes.subarray(at + 30, at + 30 + nameLength).toString("utf-8"), text: data.toString("utf-8") });
    at = start + size;
  }
  expect(bytes.readUInt32LE(at)).toBe(0x02014b50);
  return files;
}

test("AC-32: the consumer's steward proposes a drafted agreement, and only the provider's party activates it",
  async ({ page, request, policyViolations }) => {
    await signInLocally(page, "finance-steward", stewardService);
    await expect(page.getByRole("banner")).toContainText("Signed in as finance-steward, for finance-team");
    await visit(page, `/reports/${stewardship.report}`);
    await heading(page, "Report");
    await press(page, datasetRow(page, stewardship.flow.name).getByRole("link"));
    await heading(page, "Edge and findings");

    // The draft, with each term's basis. Its purpose is the steward's to write.
    const form = page.getByRole("form", { name: "Propose the drafted agreement" });
    const term = (label: string) => form.locator("dt").filter({ hasText: new RegExp(`^${label}$`) })
      .locator("xpath=following-sibling::dd[1]");
    await expect(term("cadence")).toHaveText("drafted from the median gap · 3600");
    await expect(term("volume limits")).toContainText("drafted from the delivery measurements");
    await expect(term("permitted attributes")).toHaveText('drafted from the input schemas · ["invoice_id","total"]');
    await expect(term("purpose")).toHaveText("left out: written by a person");
    await accessible(page);
    await press(page, form.getByRole("button", { name: "Check" }));
    await expect(form.getByRole("status")).toHaveText("Say why the consumer receives the data. A draft never says.");
    await typeInto(page, form.getByLabel("Purpose"), "Post billing's invoices to the ledger");

    // Leaving out a drafted term means the draft's revision ID, which names its terms, no longer fits.
    await tabTo(page, form.getByRole("checkbox", { name: "volume limits" }));
    await page.keyboard.press("Space");
    await press(page, form.getByRole("button", { name: "Check" }));
    await expect(form.getByRole("status")).toContainText("Give the revision another ID.");
    await typeInto(page, form.getByLabel("Revision ID"), "v1");
    const outcome = await check(page, form, "propose_agreement");
    await expect(outcome).toContainText("Revision v1 would be proposed.");
    const edge = outcome.locator("tbody tr");
    await expect(edge).toHaveCount(1);
    await expect(edge.locator("td")).toHaveText([`${stewardship.flow.provider} → ${stewardship.flow.consumer}`,
      `${stewardship.flow.namespace} / ${stewardship.flow.name}`, "undeclared flow", `through ${stewardship.reportEnd}`]);
    await expect(page.locator("[data-command-file] code").first()).toContainText("glineage registry send");

    const proposal = await downloadAndSend(page, form, "propose_agreement");
    expect(proposal.data).toMatchObject({ revisionId: "v1", purpose: "Post billing's invoices to the ledger", cadenceSeconds: 3600,
      permittedAttributes: ["invoice_id", "total"], origin: { kind: "evidence", reportId: stewardship.report } });
    expect(proposal.data).not.toHaveProperty("volumeLimits");
    await accessible(page);
    const agreementId = String(proposal.data.agreementId);

    // The consumer's party can't activate. The page names the party that can, and offers no action.
    await press(page, page.getByRole("link", { name: "Open the agreement" }));
    await heading(page, "Agreement");
    const revision = page.locator('section[data-revision="v1"]');
    await expect(page.locator("#revision-v1")).toHaveText("Revision v1: proposed");
    await expect(revision).toContainText("Changed from the draft: volume limits left out.");
    await expect(revision).toContainText("Only billing-team, the provider's party, can activate this revision.");
    await expect(revision.getByRole("button")).toHaveCount(0);
    await accessible(page);

    // Hiding the action is for clarity. The check route and the registry both refuse it.
    const activation = { kind: "activate_agreement", data: { agreementId, revisionId: "v1" } };
    const refused = await call(request, "finance-steward", "/api/v1/registry/checks", { commands: [activation] });
    expect(refused.status).toBe(200);
    expect(refused.body.outcomes[0]).toMatchObject({ outcome: "refused",
      refusal: { status: 403, code: "agreement_party_forbidden" } });
    const sent = await call(request, "finance-steward", "/api/v1/registry/commands", refused.body.outcomes[0].command);
    expect([sent.status, sent.body.code]).toEqual([403, "agreement_party_forbidden"]);

    // The provider's party finds the proposal awaiting it, and activates it from when the flow began.
    await signInLocally(page, "billing-steward", stewardService);
    await press(page, page.getByRole("navigation", { name: "Screens" }).getByRole("link", { name: "Awaiting" }));
    await heading(page, "Awaiting your parties");
    const awaiting = page.getByRole("table", { name: "To activate" }).locator("tbody tr");
    await expect(awaiting).toHaveCount(1);
    await expect(awaiting.locator("td").first()).toHaveText(`${agreementId} revision v1`);
    await expect(awaiting).toContainText("by finance-steward for finance-team");
    await accessible(page);
    await press(page, awaiting.getByRole("link"));
    await heading(page, "Agreement");
    const activate = page.getByRole("form", { name: "Activate revision v1" });
    await typeInto(page, activate.getByLabel("Effective time"), String(proposal.data.validFrom));
    const activated = await check(page, activate, "activate_agreement");
    await expect(activated).toContainText(`Revision v1 would be active from ${proposal.data.validFrom}.`);
    await downloadAndSend(page, activate, "activate_agreement");
    await expect(page.locator("#revision-v1")).toHaveText("Revision v1: active");
    await expect(page.getByRole("form", { name: "Suspend or terminate revision v1" })).toBeVisible();
    await accessible(page);

    // The next report finds the flow governed.
    const at = instant(new Date());
    let preview: Schemas["Report"] & { status?: string };
    const deadline = Date.now() + 20_000;
    do {
      preview = (await call(request, "reader", "/api/v1/reports/preview", { reportEnd: at, lookbackSeconds: 9 * 3600 })).body;
    } while (preview.status === "pending" && Date.now() < deadline);
    const governed = preview.rows.find((row) => row.edge.dataset.name === stewardship.flow.name)!;
    expect(governed.activeAgreement).toMatchObject({ agreementId, revisionId: "v1" });
    expect(governed.findings).not.toContain("undeclared_flow");
    expect(policyViolations).toEqual([]);
  });

test("A draft whose lineage may not show every attribute says so", async ({ page, policyViolations }) => {
  // Lineage that can't trace every field marks the drafted attributes, as M12's draft tests show. The seed's reads
  // have complete evidence, so the drafts the service returns gain the mark here, with the column lineage it comes from.
  await page.route("**/api/v1/discovery/agreements", async (route) => {
    const response = await route.fetch();
    const body = await response.json() as Schemas["AgreementDrafts"];
    for (const item of body.drafts) {
      const term = item.terms.permittedAttributes;
      if (term?.status === "drafted") Object.assign(term, { bases: ["columnLineage", "inputSchema"], lineageIncomplete: true });
    }
    await route.fulfill({ response, json: body });
  });
  await signInLocally(page, "finance-steward", stewardService);
  await visit(page, `/reports/${stewardship.report}`);
  await heading(page, "Report");
  await press(page, datasetRow(page, stewardship.flow.name).getByRole("link"));
  await heading(page, "Edge and findings");
  const form = page.getByRole("form", { name: "Propose the drafted agreement" });
  await expect(form.locator("dt").filter({ hasText: /^permitted attributes$/ }).locator("xpath=following-sibling::dd[1]"))
    .toHaveText('drafted from the column lineage and input schemas · ["invoice_id","total"]'
      + " · the lineage may not show every attribute");
  await accessible(page);
  expect(policyViolations).toEqual([]);
});

test("The provider's party revises, amends and terminates an agreement, and sees it lapsing",
  async ({ page, policyViolations }) => {
    await signInLocally(page, "crm-steward", stewardService);
    await visit(page, `/agreements/${stewardship.agreement}`);
    await heading(page, "Agreement");
    await expect(page.getByText("The provider's party is crm-team, and the consumer's is billing-team.")).toBeVisible();

    // A new revision starts from the active one's terms.
    const propose = page.getByRole("form", { name: "Propose a revision" });
    await expect(propose.getByLabel("Purpose")).toHaveValue("Bill from CRM customers");
    await typeInto(page, propose.getByLabel("Revision ID"), "v1");
    await press(page, propose.getByRole("button", { name: "Check" }));
    await expect(propose.getByRole("status")).toHaveText("The agreement already has a revision v1.");
    await typeInto(page, propose.getByLabel("Revision ID"), "v2");
    await typeInto(page, propose.getByLabel("Purpose"), "Bill and remind from CRM customers");
    const proposed = await check(page, propose, "propose_agreement");
    await expect(proposed).toContainText("Revision v2 would be proposed.");
    await expect(proposed.locator("tbody tr")).toHaveCount(1);
    await downloadAndSend(page, propose, "propose_agreement");
    await expect(page.locator("#revision-v2")).toHaveText("Revision v2: proposed");

    // With a revision active, the proposal amends it, and names the revision it replaces.
    const amend = page.getByRole("form", { name: "Amend: replace revision v1 with v2" });
    const amended = await check(page, amend, "amend_agreement");
    await expect(amended).toContainText("Revision v1 would be superseded at");
    const amendment = await downloadAndSend(page, amend, "amend_agreement");
    expect(amendment.data).toMatchObject({ revisionId: "v2", expectedPredecessorRevisionId: "v1" });
    await expect(page.locator("#revision-v2")).toHaveText("Revision v2: active");
    await expect(page.locator("#revision-v1")).toHaveText("Revision v1: superseded");
    await accessible(page);

    // A termination that takes effect in ten days.
    const ends = instant(new Date(Date.now() + 10 * 86_400_000));
    const close = page.getByRole("form", { name: "Suspend or terminate revision v2" });
    await tabTo(page, close.getByRole("radio", { name: "Suspend" }));
    await page.keyboard.press("ArrowDown");
    await expect(close.getByRole("radio", { name: "Terminate" })).toBeChecked();
    await typeInto(page, close.getByLabel("Effective time"), ends);
    const terminated = await check(page, close, "terminate_agreement");
    await expect(terminated).toContainText(`Revision v2 would be terminated at ${ends}.`);
    await downloadAndSend(page, close, "terminate_agreement");
    await expect(page.locator('section[data-revision="v2"]')).toContainText(`Closed: terminated`);
    await expect(page.locator("#revision-v2")).toHaveText("Revision v2: active");

    await press(page, page.getByRole("navigation", { name: "Screens" }).getByRole("link", { name: "Awaiting" }));
    await heading(page, "Awaiting your parties");
    const lapsing = page.getByRole("table", { name: "Lapsing within 30 days" }).locator("tbody tr");
    await expect(lapsing).toHaveCount(1);
    await expect(lapsing.locator("td")).toHaveText([`${stewardship.agreement} revision v2`, "store://crm → app://billing",
      "Bill and remind from CRM customers", `Ends ${ends}, terminated`]);
    await accessible(page);

    // The consumer's party may propose, but only the provider's can close.
    await signInLocally(page, "billing-steward", stewardService);
    await visit(page, `/agreements/${stewardship.agreement}`);
    await heading(page, "Agreement");
    await expect(page.locator('section[data-revision="v2"]'))
      .toContainText("Only crm-team, the provider's party, can suspend or terminate this revision.");
    await expect(page.getByRole("form", { name: "Propose a revision" })).toBeVisible();
    await accessible(page);
    expect(policyViolations).toEqual([]);
  });

test("The provider's party supersedes a contract version, and only it can", async ({ page, policyViolations }) => {
  const adoption = `/contracts/adoption?${new URLSearchParams(stewardship.contract)}`;
  await signInLocally(page, "billing-steward", stewardService);
  await visit(page, adoption);
  await heading(page, "Contract adoption");
  await expect(page.locator('section[aria-labelledby="supersede-heading"]'))
    .toContainText("Only crm-team, the provider's party, can supersede a version.");
  await expect(page.getByRole("form", { name: "Supersede a version" })).toHaveCount(0);

  await signInLocally(page, "crm-steward", stewardService);
  await visit(page, adoption);
  await heading(page, "Contract adoption");
  const form = page.getByRole("form", { name: "Supersede a version" });
  // The oldest version still in force comes first.
  await expect(form.getByLabel("Version")).toHaveValue("2.1.0");
  const outcome = await check(page, form, "supersede_contract_version");
  await expect(outcome).toContainText("No revision in force or awaiting activation pins this version.");
  const sent = await downloadAndSend(page, form, "supersede_contract_version");
  expect(sent.data).toEqual({ ...stewardship.contract, version: "2.1.0" });
  await expect(page.getByText(/^2\.1\.0 from /)).toBeVisible();
  await expect(form.getByLabel("Version")).toHaveValue("2.2.0");
  await accessible(page);
  expect(policyViolations).toEqual([]);
});

test("A classifier overrides a dataset's classification, then clears the override", async ({ page, policyViolations }) => {
  await signInLocally(page, "classifier", stewardService);
  await visit(page, `/classification?${new URLSearchParams(stewardship.dataset)}`);
  await heading(page, "Classification");
  const form = page.getByRole("form", { name: "Override the classification" });
  await expect(form.getByRole("radio")).toHaveCount(0);
  await choose(page, form.getByRole("combobox", { name: /^Label/ }), "confidential");
  await press(page, form.getByRole("button", { name: "Check" }));
  await expect(form.getByRole("status")).toHaveText("Give the reason for the override, which the registry records.");
  await typeInto(page, form.getByLabel("Reason"), "Customer records hold personal data");
  const outcome = await check(page, form, "set_dataset_classification");
  await expect(outcome).toContainText("The override would change from none to confidential.");
  await expect(outcome.locator("tbody tr td").last()).toHaveText("unclassified → confidential from the override");
  const set = await downloadAndSend(page, form, "set_dataset_classification");
  expect(set.data).toEqual({ namespace: stewardship.dataset.namespace, name: stewardship.dataset.name,
    classification: "confidential", reason: "Customer records hold personal data" });
  await expect(page.locator('li[data-override="confidential"]')).toBeVisible();
  await accessible(page);

  // With an override recorded, the form can clear it.
  const clear = page.getByRole("form", { name: "Override the classification" });
  await tabTo(page, clear.getByRole("radio", { name: "Set a label" }));
  await page.keyboard.press("ArrowDown");
  await expect(clear.getByRole("radio", { name: "Clear the override" })).toBeChecked();
  await expect(clear.getByRole("combobox")).toHaveCount(0);
  await typeInto(page, clear.getByLabel("Reason"), "The records were anonymised");
  const cleared = await check(page, clear, "set_dataset_classification");
  await expect(cleared).toContainText("The override would change from confidential to none.");
  expect((await downloadAndSend(page, clear, "set_dataset_classification")).data.classification).toBeNull();
  await expect(page.locator('li[data-override="cleared"]')).toBeVisible();
  expect(policyViolations).toEqual([]);
});

test("A registrar accepts a discovered endpoint group and a scope, and the ZIP holds the commands sent",
  async ({ page, policyViolations }) => {
    await signInLocally(page, "registrar", stewardService);
    await press(page, page.getByRole("navigation", { name: "Screens" }).getByRole("link", { name: "Discovery" }));
    await heading(page, "Discovery");
    const group = page.locator("article[data-group]").filter({ hasText: stewardship.discovered });
    await expect(group.locator("tbody tr")).toHaveCount(2);
    await accessible(page);

    const form = group.getByRole("form");
    await press(page, form.getByRole("button", { name: "Check" }));
    await expect(form.getByRole("status")).toHaveText("Name the party that owns the endpoint. Discovery can't know it.");
    await typeInto(page, form.getByLabel("Party"), "finance-team");
    await press(page, form.getByRole("button", { name: "Check" }));
    await expect(form.getByRole("status")).toHaveText("Checked. Nothing was recorded.");
    const outcomes = form.locator("li[data-outcome]");
    await expect(outcomes).toHaveCount(4);
    for (const [index, kind] of ["register_endpoint", "register_mapping", "set_alias", "set_alias"].entries()) {
      await expect(outcomes.nth(index)).toHaveAttribute("data-outcome", "accepted");
      await expect(outcomes.nth(index)).toHaveAttribute("data-kind", kind);
    }
    await expect(outcomes.nth(1)).toContainText("would be mapped to");
    await accessible(page);

    // The ZIP holds the four files, in the order they are sent, each as its own link gives it.
    const archive = form.getByRole("link", { name: /^All 4 files as / });
    await tabTo(page, archive);
    const [download] = await Promise.all([page.waitForEvent("download"), page.keyboard.press("Enter")]);
    const files = unzip(readFileSync(await download.path()));
    expect(files.map((file) => file.name)).toEqual(await form.locator("[data-command-file]").evaluateAll(
      (items) => items.map((item) => item.getAttribute("data-command-file"))));
    const responses: Response[] = [];
    page.on("response", (item) => {
      if (sending(item.request())) responses.push(item);
    });
    await press(page, form.getByRole("button", { name: "Send" }));
    await expect(page.getByRole("heading", { name: "Sent" })).toBeFocused();
    expect(responses.map((item) => item.request().postData())).toEqual(files.map((file) => JSON.stringify(JSON.parse(file.text))));
    for (const [index, file] of files.entries()) await keep(page, file.name, file.text, (await responses[index].json()).receiptId);
    expect(files.every((file) => file.text === `${JSON.stringify(JSON.parse(file.text), null, 2)}\n`)).toBe(true);
    // Once projection reaches the receipts, the group is registered and no longer listed.
    await expect(group).toHaveCount(0);
    await accessible(page);

    // A scope that admits the refused job, for the source the run came from.
    const scopes = page.getByRole("form", { name: "Choose the source" });
    await typeInto(page, scopes.getByLabel("Source ID"), stewardship.sourceId);
    await page.keyboard.press("Enter");
    const scope = page.locator("article[data-scope]");
    await expect(scope).toHaveCount(1);
    await expect(scope.locator("tbody tr td").first()).toHaveText("unscoped");
    const accept = scope.getByRole("form");
    const admitted = await check(page, accept, "register_source");
    await expect(admitted).toContainText("It would admit 1 refused jobs: demo-ui / unscoped.");
    const registration = await downloadAndSend(page, accept, "register_source");
    expect(registration.data.jobScopes).toContainEqual({ namespace: "demo-ui", name: "unscoped" });
    await expect(page.locator("article[data-scope]")).toHaveCount(0);
    expect(policyViolations).toEqual([]);
  });

test("Readers and producers see no write action", async ({ page, policyViolations }) => {
  await signInLocally(page, "reader", stewardService);
  await visit(page, `/agreements/${stewardship.agreement}`);
  await heading(page, "Agreement");
  await expect(page.locator('section[data-revision="v1"]')).toBeVisible();
  await expect(page.locator("form")).toHaveCount(0);
  await expect(page.locator(".who-acts")).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "A new revision" })).toHaveCount(0);

  await visit(page, `/reports/${stewardship.report}/edge?${new URLSearchParams(stewardship.flow)}`);
  await heading(page, "Edge and findings");
  await expect(page.getByRole("heading", { name: "Draft an agreement" })).toHaveCount(0);

  await visit(page, `/contracts/adoption?${new URLSearchParams(stewardship.contract)}`);
  await heading(page, "Contract adoption");
  await expect(page.getByRole("heading", { name: "Supersession" })).toHaveCount(0);
  await visit(page, `/classification?${new URLSearchParams(stewardship.dataset)}`);
  await heading(page, "Classification");
  await expect(page.locator("form.write")).toHaveCount(0);

  // The awaiting screen is for people who act for a party, so a reader's navigation leaves it out.
  await expect(page.getByRole("navigation", { name: "Screens" }).getByRole("link", { name: "Awaiting" })).toHaveCount(0);
  await visit(page, "/awaiting");
  await heading(page, "Awaiting your parties");
  await expect(page.getByText("Your sign-in acts for no party, so no agreement awaits it.")).toBeVisible();
  await accessible(page);

  await signInLocally(page, "producer", stewardService);
  const navigation = page.getByRole("navigation", { name: "Screens" });
  for (const screen of ["Agreements", "Awaiting", "Discovery", "Reports"]) {
    await expect(navigation.getByRole("link", { name: screen })).toHaveCount(0);
  }
  expect(policyViolations).toEqual([]);
});

test("No screen sets HTML from data", () => {
  const source = fileURLToPath(new URL("../src", import.meta.url));
  const files = (directory: string): string[] => readdirSync(directory).flatMap((name) => {
    const path = join(directory, name);
    return statSync(path).isDirectory() ? files(path) : /\.tsx?$/.test(name) ? [path] : [];
  });
  const setters = /dangerouslySetInnerHTML|\.innerHTML|\.outerHTML|insertAdjacentHTML|document\.write/;
  expect(files(source).filter((path) => setters.test(readFileSync(path, "utf-8")))).toEqual([]);
});
