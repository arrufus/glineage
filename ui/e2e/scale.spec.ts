import { writeFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

// tools/long_ledger.py --browser starts a service on a long ledger, issues a report for each environment, and passes the
// service's address, the reports to open, and the file for the timings. Nothing else runs this file.
// With --registers or --policies, it passes M14's or M15's pages too, each with the marks it sets once it has shown its
// documents, and the principal who opens it if not the reader.
type Opened = { environment: string; reportId: string; rows: number; edge: Record<string, string> };
type Timed = { environment: string; page: string; path: string; marks: string[]; rows?: number; subject?: string };
const service = process.env.GLINEAGE_SCALE_UI ?? "";
const scale: { reports: Opened[]; pages?: Timed[]; samples: number; output: string } = service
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

/** Open a page as a link in the interface does, and time it from the address changing to the last of the page's
 * marks, as a page with two registers has shown both. */
async function open(page: Page, path: string, mark: string | string[]) {
  const marks = typeof mark === "string" ? [mark] : mark;
  await page.evaluate((target) => {
    performance.clearMarks();
    performance.mark("glineage:open");
    window.history.pushState(null, "", `/ui${target}`);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, path);
  await page.waitForFunction((names) => names.every((name) => performance.getEntriesByName(name).length > 0), marks,
    { timeout: 120_000 });
  return page.evaluate((names) => Math.max(...names.map((name) =>
    performance.measure("open", "glineage:open", name).duration)), marks);
}

/** Go back to the report list, so the next open mounts the page afresh, as a person's would. */
async function leave(page: Page) {
  await page.evaluate(() => {
    window.history.pushState(null, "", "/ui/reports");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Reports");
}

test("Reports, edge detail, the graph and the registers open on a long ledger", async ({ browser }) => {
  test.setTimeout(60 * 60_000);
  const opens: Timed[] = [
    ...scale.reports.flatMap((item) => PAGES.map((kind) => ({ environment: item.environment, page: kind.page,
      path: kind.path(item), marks: [kind.mark], rows: item.rows }))),
    ...(scale.pages ?? []),
  ];
  const results = [];
  for (const item of opens) {
    // A new context caches nothing, so its first open loads the interface as a person's first visit does. Signing in
    // isn't timed: it depends on the person and the identity provider.
    const context = await browser.newContext();
    const page = await context.newPage();
    await page.goto(`${service}/ui/`);
    const subject = item.subject ?? "reader";
    const button = page.getByRole("button", { name: `Sign in as ${subject}`, exact: true });
    await button.waitFor();
    const loaded = await page.evaluate(() => performance.now());
    await button.click();
    await expect(page.getByRole("banner")).toContainText(`Signed in as ${subject}`);
    const first = await open(page, item.path, item.marks);
    const times = [];
    for (let sample = 0; sample < scale.samples; sample += 1) {
      await leave(page);
      times.push(await open(page, item.path, item.marks));
    }
    await context.close();
    const result = {
      environment: item.environment, page: item.page, ...(item.rows === undefined ? {} : { rows: item.rows }),
      samples: times.length, interfaceMilliseconds: Math.round(loaded), firstOpenMilliseconds: Math.round(first),
      p50Milliseconds: Math.round(percentile(times, 0.5)), p95Milliseconds: Math.round(percentile(times, 0.95)),
      maxMilliseconds: Math.round(Math.max(...times)),
    };
    results.push(result);
    console.log(`   ${item.page} of ${item.environment}: ${result.p95Milliseconds} ms at p95 over ${times.length} opens, `
      + `${result.firstOpenMilliseconds} ms on the first open after ${result.interfaceMilliseconds} ms loading the interface`);
  }
  writeFileSync(scale.output, JSON.stringify(results, null, 2));
});
