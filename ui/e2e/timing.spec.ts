import type { Page } from "@playwright/test";
import type { Schemas } from "../src/api/client";
import { expect, heading, readApi, reference, referenceService, signInLocally, test, visit } from "./fixtures";

// The graph opens a report, so it must open within the pilot profile's report budget. Each sample runs from the
// moment the address changes to the graph's first draw, which the graph marks.
const SAMPLES = 20;

function percentile(values: number[], fraction: number) {
  return [...values].sort((left, right) => left - right)[Math.ceil(values.length * fraction) - 1];
}

async function open(page: Page, path: string) {
  await page.evaluate((target) => {
    performance.clearMarks();
    performance.mark("glineage:graph-open");
    window.history.pushState(null, "", `/ui${target}`);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, path);
  await page.waitForFunction(() => performance.getEntriesByName("glineage:graph-drawn").length > 0);
  return page.evaluate(() => performance.measure("open", "glineage:graph-open", "glineage:graph-drawn").duration);
}

test("The reference workload's graph opens within the pilot's report budget", async ({ page, request, policyViolations }, info) => {
  void policyViolations;
  test.setTimeout(120_000);
  await signInLocally(page, "reader", referenceService);
  const results = [];
  for (const environment of reference.environments) {
    const report = await readApi<Schemas["Report"]>(request, "/api/v1/reports/preview", { environment }, "reader", referenceService);
    const times = [];
    for (let sample = 0; sample < SAMPLES; sample += 1) {
      await visit(page, "/reports");
      await heading(page, "Reports");
      times.push(await open(page, `/graph?environment=${encodeURIComponent(environment)}`));
    }
    // What opened is the environment's report.
    await expect(page.locator("tr[data-primary]")).toHaveCount(report.rows.length);
    const result = { environment, rows: report.rows.length, samples: SAMPLES, firstMilliseconds: Math.round(times[0]),
      p50Milliseconds: Math.round(percentile(times, 0.5)), p95Milliseconds: Math.round(percentile(times, 0.95)),
      maxMilliseconds: Math.round(Math.max(...times)), budgetMilliseconds: reference.budgetMilliseconds };
    results.push(result);
    console.log(`   The graph of ${environment}, ${result.rows} rows, opened in ${result.p95Milliseconds} ms at p95 over `
      + `${SAMPLES} opens, and ${result.firstMilliseconds} ms the first time. The budget is ${result.budgetMilliseconds} ms.`);
    expect(result.p95Milliseconds).toBeLessThanOrEqual(reference.budgetMilliseconds);
  }
  await info.attach("graph-timing.json", { body: JSON.stringify(results, null, 2), contentType: "application/json" });
});
