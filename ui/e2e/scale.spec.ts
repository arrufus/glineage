import { writeFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

// tools/long_ledger.py --browser starts a service on a long ledger, issues a report for each environment, and passes the
// service's address, the reports to open, and the file for the timings. Nothing else runs this file.
type Opened = { environment: string; reportId: string; rows: number; edge: Record<string, string> };
const service = process.env.GLINEAGE_SCALE_UI ?? "";
const scale: { reports: Opened[]; samples: number; output: string } = service
  ? JSON.parse(process.env.GLINEAGE_SCALE ?? "")
  : { reports: [], samples: 0, output: "" };

test.skip(!service, "Only tools/long_ledger.py --browser runs this, against a long ledger");

// Each page marks when it first shows its document, or for the graph, when it first draws.
const PAGES = [
  { page: "report", mark: "glineage:report-shown", path: (item: Opened) => `/reports/${item.reportId}` },
  { page: "edge detail", mark: "glineage:edge-shown",
    path: (item: Opened) => `/reports/${item.reportId}/edge?${new URLSearchParams(item.edge)}` },
  { page: "graph", mark: "glineage:graph-drawn", path: (item: Opened) => `/reports/${item.reportId}/graph` },
];

function percentile(values: number[], fraction: number) {
  return [...values].sort((left, right) => left - right)[Math.ceil(values.length * fraction) - 1];
}

/** Open a page as a link in the interface does, and time it from the address changing to the page's mark. */
async function open(page: Page, path: string, mark: string) {
  await page.evaluate((target) => {
    performance.clearMarks();
    performance.mark("glineage:open");
    window.history.pushState(null, "", `/ui${target}`);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, path);
  await page.waitForFunction((name) => performance.getEntriesByName(name).length > 0, mark, { timeout: 120_000 });
  return page.evaluate((name) => performance.measure("open", "glineage:open", name).duration, mark);
}

/** Go back to the report list, so the next open mounts the page afresh, as a person's would. */
async function leave(page: Page) {
  await page.evaluate(() => {
    window.history.pushState(null, "", "/ui/reports");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Reports");
}

test("Reports, edge detail and the graph open on a long ledger", async ({ browser }) => {
  test.setTimeout(60 * 60_000);
  const results = [];
  for (const item of scale.reports) {
    for (const kind of PAGES) {
      // A new context caches nothing, so its first open loads the interface as a person's first visit does. Signing in
      // isn't timed: it depends on the person and the identity provider.
      const context = await browser.newContext();
      const page = await context.newPage();
      await page.goto(`${service}/ui/`);
      const button = page.getByRole("button", { name: "Sign in as reader", exact: true });
      await button.waitFor();
      const loaded = await page.evaluate(() => performance.now());
      await button.click();
      await expect(page.getByRole("banner")).toContainText("Signed in as reader");
      const first = await open(page, kind.path(item), kind.mark);
      const times = [];
      for (let sample = 0; sample < scale.samples; sample += 1) {
        await leave(page);
        times.push(await open(page, kind.path(item), kind.mark));
      }
      await context.close();
      const result = {
        environment: item.environment, page: kind.page, rows: item.rows, samples: times.length,
        interfaceMilliseconds: Math.round(loaded), firstOpenMilliseconds: Math.round(first),
        p50Milliseconds: Math.round(percentile(times, 0.5)), p95Milliseconds: Math.round(percentile(times, 0.95)),
        maxMilliseconds: Math.round(Math.max(...times)),
      };
      results.push(result);
      console.log(`   ${kind.page} of ${item.environment}: ${result.p95Milliseconds} ms at p95 over ${times.length} opens, `
        + `${result.firstOpenMilliseconds} ms on the first open after ${result.interfaceMilliseconds} ms loading the interface`);
    }
  }
  writeFileSync(scale.output, JSON.stringify(results, null, 2));
});
