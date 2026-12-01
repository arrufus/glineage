import type { Page } from "@playwright/test";
import type { Schemas } from "../src/api/client";
import { CANDIDATE, COLOURS } from "../src/colours";
import { FINDING_CODES } from "../src/findings";
import { accessible, choose, expect, heading, readApi, scenario, signInLocally, tabTo, test, visit } from "./fixtures";

type Report = Schemas["Report"];
type Line = { source: string; target: string; primary: string; colour: string; dashed: boolean };

const precedence = (code: string) => {
  const index = FINDING_CODES.indexOf(code as Schemas["FindingCode"]);
  return index < 0 ? FINDING_CODES.length : index;
};

/** The lines the API's rows call for: one per provider and consumer, coloured by the highest-precedence primary. */
function expectedLines(report: Report) {
  const counted = new Map<string, Line>();
  for (const row of report.rows) {
    const key = `${row.edge.providerId} ${row.edge.consumerId}`;
    const primary = row.primary ?? "none";
    const found = counted.get(key);
    if (!found || precedence(primary) < precedence(found.primary)) {
      counted.set(key, { source: row.edge.providerId, target: row.edge.consumerId, primary, colour: COLOURS[primary], dashed: false });
    }
  }
  const candidates = new Map<string, Line>();
  for (const item of report.inferredCandidates ?? []) {
    candidates.set(`${item.edge.providerId} ${item.edge.consumerId}`, {
      source: item.edge.providerId, target: item.edge.consumerId, primary: "candidate", colour: CANDIDATE, dashed: true });
  }
  return [...counted.values(), ...candidates.values()];
}

async function drawn(page: Page): Promise<Line[]> {
  return JSON.parse((await page.getByRole("img", { name: /Graph of endpoints and edges/ }).getAttribute("data-edges"))!);
}

const order = (lines: Line[]) => [...lines].sort((left, right) => `${left.source} ${left.target}`.localeCompare(`${right.source} ${right.target}`));

test("AC-27: the graph colours edges by primary finding and draws inferred candidates distinct and uncounted",
  async ({ page, request, policyViolations }) => {
    void policyViolations;
    const report = await readApi<Report>(request, `/api/v1/reports/${scenario.first}`);
    const lines = expectedLines(report);
    const counted = lines.filter((line) => !line.dashed);
    const candidates = lines.filter((line) => line.dashed);
    expect(new Set(counted.map((line) => line.primary)).size).toBeGreaterThan(1);
    expect(candidates.length).toBeGreaterThan(0);
    // The candidate's grey differs from every finding's colour, and its dashes set it apart as well.
    expect(Object.values(COLOURS)).not.toContain(CANDIDATE);

    await signInLocally(page, "reader");
    await visit(page, `/reports/${scenario.first}`);
    await heading(page, "Report");
    await tabTo(page, page.getByRole("link", { name: "Show this report as a graph" }));
    await page.keyboard.press("Enter");
    await heading(page, "Report graph");
    const endpoints = new Set(lines.flatMap((line) => [line.source, line.target]));
    await expect(page.getByTestId("graph-summary")).toHaveText(
      `The whole environment: ${endpoints.size} endpoints and ${report.rows.length} edges, drawn as ${counted.length} lines `
      + `coloured by primary finding. ${candidates.length === 1 ? "1 inferred candidate is" : `${candidates.length} inferred candidates are`} `
      + "dashed and not counted.");
    expect(order(await drawn(page))).toEqual(order(lines));
    // The table lists every row and every candidate, whatever the graph shows.
    await expect(page.locator("tr[data-primary]")).toHaveCount(report.rows.length);
    await expect(page.locator("tr[data-candidate]")).toHaveCount(report.inferredCandidates!.length);
    await expect(page.getByRole("list", { name: "Colours" })).toContainText("inferred candidate, not counted");
    await accessible(page);
  });

test("AC-27: a large environment opens as the neighbourhood of its busiest endpoint, and widens a step at a time",
  async ({ page, request, policyViolations }) => {
    void policyViolations;
    const report = await readApi<Report>(request, `/api/v1/reports/${scenario.first}`);
    await signInLocally(page, "reader");
    // A limit of three endpoints makes the scenario's six a large environment.
    await visit(page, `/reports/${scenario.first}/graph?limit=3`);
    await heading(page, "Report graph");
    const summary = page.getByTestId("graph-summary");
    // Billing and CRM each have four rows with findings, and the tie goes to the first name.
    await expect(summary).toHaveText(
      "Within 1 step of app://billing: 3 endpoints and 4 edges, drawn as 2 lines coloured by primary finding. No inferred candidates.");
    await expect(page.getByLabel("Centre on")).toHaveValue("app://billing");
    await expect(page.locator("tr[data-primary]")).toHaveCount(report.rows.length);
    await accessible(page);

    const widen = page.getByRole("button", { name: "Widen by one step" });
    await tabTo(page, widen);
    await page.keyboard.press("Enter");
    await expect(summary).toHaveText(
      "Within 2 steps of app://billing: 4 endpoints and 5 edges, drawn as 3 lines coloured by primary finding. No inferred candidates.");
    // Nothing more connects to the neighbourhood, so it can't widen further.
    await expect(widen).toBeDisabled();

    await choose(page, page.getByLabel("Centre on"), "app://relay-writer");
    await expect(summary).toHaveText(
      "Within 1 step of app://relay-writer: 2 endpoints and 0 edges, drawn as 0 lines coloured by primary finding. "
      + "1 inferred candidate is dashed and not counted.");
    await choose(page, page.getByLabel("Centre on"), "The whole environment");
    await expect(summary).toContainText("The whole environment: 6 endpoints");
  });
