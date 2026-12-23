import type { Page } from "@playwright/test";
import type { Schemas } from "../src/api/client";
import { accessible, expect, heading, readApi, registers, registersService, signInLocally, tabTo, test } from "./fixtures";

type Report = Schemas["Report"];

// M16's screens, on the registers' service, whose dataset a file harvester found a finance dashboard reading.
const read = <T,>(path: string, request: Parameters<typeof readApi>[0], subject = "reviewer") =>
  readApi<T>(request, path, undefined, subject, registersService);

async function press(page: Page, target: ReturnType<Page["locator"]>) {
  await tabTo(page, target);
  await page.keyboard.press("Enter");
}

test("M16: a report counts harvested coverage, and the dashboard's edge names its scope and its read counts",
  async ({ page, request, policyViolations }) => {
    void policyViolations;
    const report = await read<Report>(`/api/v1/reports/${registers.report}`, request);
    const edges = report.coverage.edges;
    expect(edges.harvested).toBeGreaterThanOrEqual(1);
    await signInLocally(page, "reviewer", registersService);
    await heading(page, "Reports");
    await press(page, page.locator(`a[href="/ui/reports/${registers.report}"]`));
    await heading(page, "Report");
    for (const group of ["endpoints", "edges"] as const) {
      const counts = report.coverage[group];
      await expect(page.locator(`tr[data-coverage="${group}"] td`)).toHaveText(
        [counts.total, counts.instrumented, counts.harvested ?? 0, counts.silent, counts.unobserved].map(String));
    }
    await accessible(page);

    const row = report.rows.find((item) => item.edge.consumerId === registers.dashboard)!;
    expect(row.coverage.level).toBe("harvested");
    expect(row.coverage.scopeId).toBe(registers.harvestScope);
    await press(page, page.locator("tbody tr").filter({ hasText: registers.dashboard }).getByRole("link").first());
    await heading(page, "Edge and findings");
    const coverage = page.locator("section[aria-labelledby=coverage-detail]");
    await expect(coverage).toContainText("Levelharvested");
    await expect(coverage).toContainText(`Scope${registers.harvestScope}`);
    // One observation for each harvested hour, each with the distinct queries that read the table in it.
    const observations = row.observations!;
    expect(observations.map((item) => item.readCount)).toEqual([2, 1]);
    const cells = page.locator("section[aria-labelledby=observations-heading] td[data-reads]");
    await expect(cells).toHaveText(observations.map((item) => {
      const period = item.reportedPeriods![0];
      return `${item.readCount} ${item.readCount === 1 ? "read" : "reads"} between ${period.start} and ${period.end}`;
    }));
    // The second hour read email, which the agreement doesn't permit.
    await expect(page.locator("li[data-finding=out_of_scope_attributes]")).toBeVisible();
    await accessible(page);
  });

test("M16: the operations page gives each monitor's coverage level beside its freshness", async ({ page, request, policyViolations }) => {
  void policyViolations;
  const status = await read<Schemas["OperatorStatus"]>("/api/v1/operator/status", request, "watcher");
  const harvester = status.monitoring.find((item) => item.scopeId === registers.harvestScope)!;
  expect([harvester.level, harvester.status]).toEqual(["harvested", "live"]);
  await signInLocally(page, "watcher", registersService);
  await press(page, page.getByRole("navigation", { name: "Screens" }).getByRole("link", { name: "Operations" }));
  await heading(page, "Operations");
  const cells = page.locator(`tr[data-scope="${registers.harvestScope}"] td`);
  await expect(cells.nth(3)).toHaveText("live");
  await expect(cells.nth(4)).toHaveText("harvested");
  await expect(cells.nth(5)).toHaveText(harvester.latestSignal!);
  await accessible(page);
});
