import { readFileSync } from "node:fs";
import type { APIRequestContext, Locator, Page } from "@playwright/test";
import type { Schemas } from "../src/api/client";
import {
  accessible, choose, expect, heading, readApi, registers, registersService, signInLocally, tabTo, test, visit, words,
} from "./fixtures";

type Register = Schemas["ConsumerRegister"];
type Impact = Schemas["Impact"];
type Transfers = Schemas["TransferRegister"];

const { dataset, contract } = registers;
// Every page reads at the report's end, so the browser, the API and the exports read the same register.
const at = registers.reportEnd;
const datasetQuery = new URLSearchParams({ namespace: dataset.namespace, name: dataset.name, at });

const read = <T,>(request: APIRequestContext, path: string, subject = "reader") =>
  readApi<T>(request, path, undefined, subject, registersService);

const tokens = new Map<string, string>();

/** An export's text, made by the API for the reviewer, to compare with the file the browser saves. */
async function exported(request: APIRequestContext, path: string) {
  if (!tokens.has("reviewer")) {
    const signed = await request.post(`${registersService}/api/v1/local-sign-in`, { data: { subject: "reviewer" } });
    tokens.set("reviewer", (await signed.json()).token);
  }
  const response = await request.get(`${registersService}${path}`, { headers: { Authorization: `Bearer ${tokens.get("reviewer")}` } });
  expect(response.ok(), `${path} returned ${response.status()}`).toBe(true);
  return response.text();
}

async function press(page: Page, target: Locator) {
  await tabTo(page, target);
  await page.keyboard.press("Enter");
}

async function typeInto(page: Page, field: Locator, text: string) {
  await tabTo(page, field);
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.press("Backspace");
  await page.keyboard.type(text);
}

/** Export a register by keyboard, and return the saved file's name and text. */
async function save(page: Page, group: Locator, button: "Export CSV" | "Export JSON") {
  await press(page, group.getByRole("button", { name: button }));
  const link = group.getByRole("link");
  await expect(link).toBeVisible();
  await tabTo(page, link);
  const [download] = await Promise.all([page.waitForEvent("download"), page.keyboard.press("Enter")]);
  return { name: download.suggestedFilename(), text: readFileSync(await download.path(), "utf-8") };
}

const unstamped = (text: string) => {
  const { exportedAt, ...rest } = JSON.parse(text);
  expect(Date.parse(exportedAt)).not.toBeNaN();
  return rest;
};

const rows = (page: Page) => page.locator("table").first().locator("tbody tr");

test("AC-33: the dataset page lists who reads the dataset, as the register does, opened by keyboard", async ({ page, request, policyViolations }) => {
  void policyViolations;
  const register = await read<Register>(request, `/api/v1/consumers?${datasetQuery}`);
  await signInLocally(page, "reader", registersService);
  await press(page, page.getByRole("navigation", { name: "Screens" }).getByRole("link", { name: "Datasets" }));
  await heading(page, "Datasets");
  await accessible(page);
  const form = page.getByRole("form", { name: "Open a dataset" });
  await typeInto(page, form.getByLabel("Namespace"), dataset.namespace);
  await typeInto(page, form.getByLabel("Name", { exact: true }), dataset.name);
  await page.keyboard.press("Enter");
  await expect(page.locator("dl.facts").first()).toContainText(`${dataset.namespace} / ${dataset.name}`);
  // The same register at the report's end.
  await typeInto(page, page.getByRole("form", { name: "Choose the time and period" }).getByLabel("At"), at);
  await page.keyboard.press("Enter");
  await expect(page.getByText(`at ${register.at}, checkpoint ${register.checkpoint}`)).toBeVisible();
  await expect(rows(page)).toHaveCount(register.items.length);
  for (const [index, item] of register.items.entries()) {
    const row = rows(page).nth(index);
    await expect(row).toHaveAttribute("data-consumer", item.edge.consumerId);
    await expect(row).toHaveAttribute("data-evidence", item.evidence);
    await expect(row.locator("td").nth(8)).toHaveText(item.coverage.level);
  }
  const billing = page.locator(`tr[data-consumer="${registers.billing}"]`);
  await expect(billing).toContainText(`${registers.agreement} v1 active`);
  await expect(billing).toContainText("ODCS crm-customer 2.1.0, current");
  await expect(billing).toContainText("email (1 of 1 with complete column evidence)");
  await expect(page.locator(`tr[data-consumer="${registers.marketing}"]`)).toContainText("No agreement, 1 proposal awaits activation");
  await expect(page.locator(`tr[data-consumer="${registers.gateway}"]`)).toContainText("No agreement");
  // Read through confirmed transit, and listed apart when only inference reaches it.
  await expect(page.locator(`tr[data-consumer="${registers.analytics}"]`)).toContainText(`through ${registers.relays.join(", ")}`);
  await expect(page.locator("tr[data-inferred]")).toHaveCount(register.inferred!.length);
  await expect(page.locator(`tr[data-inferred="${registers.archive}"]`)).toBeVisible();
  // The contract that describes the dataset, and its classification.
  await expect(page.locator("dl.facts").first()).toContainText("ODCS crm-customer 2.2.0");
  // A reader may read the register, but not export it.
  await expect(page.getByRole("button", { name: "Export CSV" })).toHaveCount(0);
  await accessible(page);
});

test("AC-33: the export buttons appear with the grant, and save the API's exports", async ({ page, request, policyViolations }) => {
  void policyViolations;
  await signInLocally(page, "reviewer", registersService);
  await visit(page, `/datasets?${datasetQuery}`);
  const group = page.getByRole("group", { name: "Export this dataset's consumers" });
  await expect(group).toBeVisible();
  const csv = await save(page, group, "Export CSV");
  const register = await read<Register>(request, `/api/v1/consumers?${datasetQuery}`);
  expect(csv.name).toBe(`glineage-consumers-dataset_postgres_crm-db_5432_${dataset.name}-checkpoint-${register.checkpoint}.csv`);
  expect(csv.text).toBe(await exported(request, `/api/v1/exports/consumers?${datasetQuery}&format=csv`));
  expect(csv.text.trimEnd().split("\r\n")).toHaveLength(register.items.length + (register.inferred?.length ?? 0) + 1);
  const json = await save(page, group, "Export JSON");
  expect(json.name).toBe(csv.name.replace(/\.csv$/, ".json"));
  expect(unstamped(json.text)).toEqual(unstamped(await exported(request, `/api/v1/exports/consumers?${datasetQuery}&format=json`)));
  await accessible(page);
});

test("AC-33: a harvested warehouse consumer shows its agreement, the columns it read and its coverage, and exports",
  async ({ page, request, policyViolations }) => {
    void policyViolations;
    const register = await read<Register>(request, `/api/v1/consumers?${datasetQuery}`);
    const item = register.items.find((row) => row.edge.consumerId === registers.dashboard)!;
    expect(item.coverage.level).toBe("harvested");
    expect(item.attributes.read.map((entry) => entry.name).sort()).toEqual(["address.city", "customer_id", "email"]);
    await signInLocally(page, "reviewer", registersService);
    await press(page, page.getByRole("navigation", { name: "Screens" }).getByRole("link", { name: "Datasets" }));
    const form = page.getByRole("form", { name: "Open a dataset" });
    await typeInto(page, form.getByLabel("Namespace"), dataset.namespace);
    await typeInto(page, form.getByLabel("Name", { exact: true }), dataset.name);
    await page.keyboard.press("Enter");
    await typeInto(page, page.getByRole("form", { name: "Choose the time and period" }).getByLabel("At"), at);
    await page.keyboard.press("Enter");
    const row = page.locator(`tr[data-consumer="${registers.dashboard}"]`);
    await expect(row).toHaveAttribute("data-evidence", item.evidence);
    await expect(row).toContainText("crm-dashboard v1 active");
    // The dashboard reads a pinned dataset: its agreement pins the contract's 2.1.0, as billing's does.
    await expect(row).toContainText("ODCS crm-customer 2.1.0, current");
    const { complete, total } = item.attributes.observations;
    await expect(row.locator("td").nth(6)).toHaveText(
      `${item.attributes.read.map((entry) => entry.name).join(", ")} (${complete} of ${total} with complete column evidence)`);
    await expect(row.locator("td").nth(8)).toHaveText("harvested");
    await accessible(page);
    // The export says the same: the CSV's row for the dashboard, and the JSON's item.
    const group = page.getByRole("group", { name: "Export this dataset's consumers" });
    const csv = await save(page, group, "Export CSV");
    const [header, ...lines] = csv.text.trimEnd().split("\r\n");
    const columns = header.split(",");
    const dashboard = lines.map((line) => line.split(",")).find((cells) => cells.includes(registers.dashboard))!;
    expect(dashboard[columns.indexOf("coverage")]).toBe("harvested");
    const json = await save(page, group, "Export JSON");
    const exportedItem = (JSON.parse(json.text).items as Register["items"]).find(
      (row) => row.edge.consumerId === registers.dashboard)!;
    expect(exportedItem.coverage.level).toBe("harvested");
    expect(exportedItem.attributes.read).toEqual(item.attributes.read);
    await accessible(page);
  });

test("AC-33: an endpoint's page shows its record, what it provides and what it consumes", async ({ page, request, policyViolations }) => {
  void policyViolations;
  await signInLocally(page, "reader", registersService);
  await visit(page, `/datasets?${datasetQuery}`);
  await press(page, page.locator(`tr[data-consumer="${registers.billing}"]`).getByRole("link", { name: registers.billing }));
  await heading(page, "Endpoint");
  const consumes = await read<Register>(request, `/api/v1/consumers?${new URLSearchParams({ endpointId: registers.billing, role: "consumer" })}`);
  const facts = page.locator("dl.facts").first();
  await expect(facts).toContainText("application");
  await expect(facts).toContainText("billing-team");
  const provides = page.getByRole("region", { name: "Provides" });
  await expect(provides).toContainText("This endpoint provides nothing");
  const consumed = page.getByRole("region", { name: "Consumes" }).locator("tbody tr");
  await expect(consumed).toHaveCount(consumes.items.length);
  await expect(consumed.filter({ hasText: registers.feed.name })).toHaveAttribute("data-provider", registers.landing);
  await accessible(page);
  // A boundary endpoint names its direction and counterparty.
  await press(page, consumed.filter({ hasText: registers.feed.name }).getByRole("link", { name: registers.landing }));
  await expect(page.locator("dl.facts").first()).toContainText("inbound");
  await expect(page.locator("dl.facts").first()).toContainText("Vendor Ltd (vendor)");
  await accessible(page);
});

test("AC-34: checking a change to the dataset's attributes lists who it affects", async ({ page, request, policyViolations }) => {
  void policyViolations;
  const change = new URLSearchParams({ providerId: dataset.providerId, namespace: dataset.namespace, name: dataset.name,
    attribute: "email", at });
  const impact = await read<Impact>(request, `/api/v1/impact?${change}`);
  await signInLocally(page, "reader", registersService);
  await visit(page, `/datasets?${datasetQuery}`);
  const form = page.getByRole("form", { name: "Check a change" });
  await typeInto(page, form.getByLabel("Attributes to change"), "email");
  await page.keyboard.press("Enter");
  await heading(page, "Impact of a change");
  await expect(page.getByTestId("impact-counts")).toHaveText(`${impact.counts.affected} affected, ${impact.counts.unknown}`
    + ` unknown, ${impact.counts.unaffected} unaffected, and ${impact.counts.inferred} inferred`);
  const consumers = page.locator("tbody tr[data-status]");
  await expect(consumers).toHaveCount(impact.consumers.length);
  for (const [index, item] of impact.consumers.entries()) {
    await expect(consumers.nth(index)).toHaveAttribute("data-consumer", item.edge.consumerId);
    await expect(consumers.nth(index)).toHaveAttribute("data-status", item.status);
  }
  await expect(page.locator(`tr[data-consumer="${registers.billing}"]`)).toContainText("reads email (permitted)");
  await expect(page.locator(`tr[data-consumer="${registers.marketing}"]`)).toContainText("reads only address.city");
  await expect(page.locator(`tr[data-consumer="${registers.gateway}"]`)).toContainText("no column evidence");
  await accessible(page);
});

test("AC-34: the adoption view offers a contract change, which lists who the new version breaks", async ({ page, request, policyViolations }) => {
  void policyViolations;
  const change = new URLSearchParams({ providerId: contract.providerId, type: contract.type, id: contract.id,
    fromVersion: contract.fromVersion, toVersion: contract.toVersion });
  const impact = await read<Impact>(request, `/api/v1/impact?${change}`);
  await signInLocally(page, "reader", registersService);
  await visit(page, `/contracts/adoption?${new URLSearchParams({ providerId: contract.providerId, type: contract.type, id: contract.id })}`);
  await press(page, page.getByRole("link", { name: `${contract.fromVersion} to ${contract.toVersion}` }));
  await heading(page, "Impact of a change");
  const customers = page.locator('tr[data-contract-dataset="customers"]');
  await expect(customers).toContainText("drops email");
  await expect(customers).toContainText("retypes customer_id");
  const consumers = page.locator("tbody tr[data-status]");
  await expect(consumers).toHaveCount(impact.consumers.length);
  const billing = impact.consumers.find((item) => item.edge.consumerId === registers.billing)!;
  await expect(page.locator(`tr[data-consumer="${registers.billing}"]`)).toContainText(billing.status);
  await expect(page.locator(`tr[data-consumer="${registers.billing}"] td`).nth(5)).toHaveText(words(billing.pin!.admits));
  // The retype reaches the analytics store through the relays.
  const analytics = page.locator(`tr[data-consumer="${registers.analytics}"]`);
  await expect(analytics).toHaveAttribute("data-status", "affected");
  await expect(analytics).toContainText("customer_id");
  await accessible(page);
});

test("AC-35: the transfer register lists outbound first, filters by direction, and exports", async ({ page, request, policyViolations }) => {
  void policyViolations;
  const register = await read<Transfers>(request, `/api/v1/transfers?${new URLSearchParams({ at })}`);
  await signInLocally(page, "reviewer", registersService);
  await visit(page, `/transfers?${new URLSearchParams({ at })}`);
  await heading(page, "External transfers");
  const transfers = page.locator("tbody tr[data-transfer]");
  await expect(transfers).toHaveCount(register.items.length);
  for (const [index, item] of register.items.entries()) {
    await expect(transfers.nth(index)).toHaveAttribute("data-transfer", item.boundary.endpointId);
    await expect(transfers.nth(index)).toHaveAttribute("data-direction", item.direction);
  }
  const gateway = page.locator(`tr[data-transfer="${registers.gateway}"]`);
  await expect(gateway).toContainText("Acme Bank (bank)");
  await expect(gateway).toContainText("No agreement");
  await expect(gateway).toContainText(`undeclared flow in the report through ${registers.reportEnd}`);
  await accessible(page);
  const json = await save(page, page.getByRole("group", { name: "Export the transfer register" }), "Export JSON");
  expect(json.name).toBe(`glineage-transfers-all-checkpoint-${register.checkpoint}.json`);
  expect(unstamped(json.text)).toEqual(unstamped(await exported(request, `/api/v1/exports/transfers?${new URLSearchParams({ at })}&format=json`)));
  await choose(page, page.getByLabel("Direction"), "Inbound");
  await expect(transfers).toHaveCount(register.items.filter((item) => item.direction === "inbound").length);
  await expect(transfers.first()).toContainText("Vendor Ltd (vendor)");
  await accessible(page);
});

test("The register pages are reached from reports, agreements, classifications and the graph", async ({ page, policyViolations }) => {
  void policyViolations;
  await signInLocally(page, "reader", registersService);
  const edge = new URLSearchParams({ provider: dataset.providerId, consumer: registers.billing, namespace: dataset.namespace,
    name: dataset.name });
  await visit(page, `/reports/${registers.report}/edge?${edge}`);
  await press(page, page.getByRole("link", { name: `${dataset.namespace} / ${dataset.name}` }));
  await heading(page, "Datasets");
  await expect(page.locator("dl.facts").first()).toContainText(`${dataset.namespace} / ${dataset.name}`);
  await visit(page, `/agreements/${registers.agreement}`);
  await press(page, page.locator("section[data-revision]").getByRole("link", { name: registers.billing }));
  await heading(page, "Endpoint");
  await visit(page, `/classification?${new URLSearchParams({ providerId: dataset.providerId, namespace: dataset.namespace,
    name: dataset.name })}`);
  await press(page, page.getByRole("link", { name: "Who reads this dataset" }));
  await heading(page, "Datasets");
  await visit(page, "/graph?environment=production");
  await choose(page, page.getByLabel("Centre on"), registers.gateway);
  await press(page, page.getByRole("link", { name: `What ${registers.gateway} provides and consumes` }));
  await heading(page, "Endpoint");
  await expect(page.locator("dl.facts").first()).toContainText("Acme Bank (bank)");
});
