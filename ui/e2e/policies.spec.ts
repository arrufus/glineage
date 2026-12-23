import type { APIRequestContext, Locator, Page } from "@playwright/test";
import type { Schemas } from "../src/api/client";
import {
  accessible, choose, expect, heading, policies, policiesService, readApi, signInLocally, tabTo, test, words,
} from "./fixtures";

type Results = Schemas["ReportPolicyResults"];
type Result = Schemas["PolicyCheckResult"];
type Delivery = Schemas["WebhookDelivery"];

const read = <T,>(request: APIRequestContext, path: string, subject = "reader", body?: unknown) =>
  readApi<T>(request, path, body, subject, policiesService);

async function press(page: Page, target: Locator) {
  await tabTo(page, target);
  await page.keyboard.press("Enter");
}

async function openReport(page: Page, reportEnd: string) {
  await press(page, page.getByRole("navigation", { name: "Screens" }).getByRole("link", { name: "Reports" }));
  await heading(page, "Reports");
  await press(page, page.getByRole("link", { name: reportEnd, exact: true }));
  await heading(page, "Report");
}

const section = (page: Page) => page.getByTestId("policies");

/** A policy's result as the section shows it: its heading, each rule's row, and each failed or unknown rule's items. */
async function expectResult(page: Page, result: Result) {
  const shown = section(page).locator(`[data-policy="${result.policy.policyId}"]`);
  await expect(shown).toHaveAttribute("data-outcome", result.outcome);
  await expect(shown.getByRole("heading", { level: 3 })).toHaveText(
    `${result.policy.title}: ${result.outcome === "pass" ? "passes" : "fails"}`);
  await expect(shown.locator("tr[data-rule]")).toHaveCount(result.rules.length);
  for (const rule of result.rules) {
    await expect(shown.locator(`tr[data-rule="${rule.ruleId}"]`).locator("th, td")).toHaveText(
      [rule.ruleId, words(rule.kind), rule.result, rule.reason]);
    const items = shown.locator(`[data-items="${rule.ruleId}"] li`);
    if (rule.result === "pass") {
      await expect(items).toHaveCount(0);
      continue;
    }
    await expect(items).toHaveCount(rule.items.length);
    for (const [index, item] of rule.items.entries()) {
      if ("edge" in item) {
        await expect(items.nth(index)).toContainText(`${item.edge.providerId} → ${item.edge.consumerId}, `
          + `${item.edge.dataset.namespace} / ${item.edge.dataset.name}: `);
        await expect(items.nth(index)).toContainText(`coverage ${item.coverage.level}`);
      } else {
        await expect(items.nth(index)).toContainText(`agreement ${item.agreement.agreementId}`);
      }
    }
  }
}

test("A scheduled report shows the policy results its run stored, and an unknown rule's row opens by keyboard",
  async ({ page, request, policyViolations }) => {
    void policyViolations;
    const stored = await read<Results>(request, `/api/v1/reports/${policies.scheduled}/policies`);
    expect(stored.source).toBe("schedule");
    const [result] = stored.results as Result[];
    await signInLocally(page, "reader", policiesService);
    await openReport(page, result.report.reportEnd);
    await expect(page.getByTestId("policy-source")).toHaveText(`Schedule ${policies.schedule} issued this report for its `
      + `run at ${stored.runAt}. These are the results its run stored and sent.`);
    await expectResult(page, result);
    // Unknown counts as a failure in this policy, and the section says so.
    await expect(section(page)).toContainText("2 rules pass, 0 fail and 2 are unknown. An unknown rule fails this policy.");
    await accessible(page);

    const unknown = result.rules.find((rule) => rule.result === "unknown")!;
    const item = unknown.items[0] as Extract<Schemas["PolicyResultItem"], { edge: unknown }>;
    await press(page, section(page).locator(`[data-items="${unknown.ruleId}"]`).getByRole("link").first());
    await heading(page, "Edge and findings");
    await expect(page.locator("dl.facts").first()).toContainText(`${item.edge.dataset.namespace} / ${item.edge.dataset.name}`);
    await expect(page.locator("dl.facts").first()).toContainText(item.edge.consumerId);
    await accessible(page);
  });

test("A report issued by hand has the policies that apply checked when it opens", async ({ page, request, policyViolations }) => {
  void policyViolations;
  const checked = await read<Results>(request, `/api/v1/reports/${policies.byHand}/policies`);
  expect(checked.source).toBe("checked");
  const [result] = checked.results as Result[];
  expect(result.outcome).toBe("fail");
  await signInLocally(page, "reader", policiesService);
  await openReport(page, result.report.reportEnd);
  await expect(page.getByTestId("policy-source")).toContainText("No schedule issued this report, so the policies that "
    + "apply to its environment were checked when this page opened");
  await expectResult(page, result);
  // The undeclared export to the partner fails both rules that read outbound rows.
  for (const rule of ["no-undeclared-personal-outbound", "outbound-authority"]) {
    await expect(section(page).locator(`tr[data-rule="${rule}"]`)).toHaveAttribute("data-result", "fail");
    await expect(section(page).locator(`[data-items="${rule}"]`)).toContainText("store://crm → boundary://partner-api");
  }
  await accessible(page);

  // The schedule's passing report, for comparison, lists no items.
  const passing = await read<Results>(request, `/api/v1/reports/${policies.passing}/policies`);
  await openReport(page, (passing.results[0] as Result).report.reportEnd);
  await expectResult(page, passing.results[0] as Result);
  await expect(section(page).locator("li")).toHaveCount(0);
  await accessible(page);
});

test("A preview checks the policies that apply to its environment", async ({ page, request, policyViolations }) => {
  void policyViolations;
  const { reportEnd, environment, lookbackSeconds } = policies.preview;
  const expected = await read<Result>(request, "/api/v1/policy-checks", "reader",
    { policyId: policies.policy, preview: { reportEnd, environment, lookbackSeconds: Number(lookbackSeconds) } });
  await signInLocally(page, "reader", policiesService);
  await heading(page, "Reports");
  for (const [label, value] of [["Report end", reportEnd], ["Environment", environment], ["Lookback in seconds", lookbackSeconds]]) {
    await tabTo(page, page.getByLabel(label));
    await page.keyboard.type(value);
  }
  await page.keyboard.press("Enter");
  await heading(page, "Report preview");
  await expect(page.getByTestId("policy-source")).toHaveText(`A preview isn't issued, so the policies that apply to `
    + `${environment} were checked against it when this page opened.`);
  await expectResult(page, expected);
  await accessible(page);
});

function lastResponse(delivery: Delivery) {
  const last = delivery.attempts.at(-1)!;
  const took = last.durationMs === undefined ? "" : ` after ${last.durationMs} ms`;
  return last.error ? `${last.error.message}${took}` : `HTTP ${last.status}${took}`;
}

async function expectDeliveries(page: Page, deliveries: Delivery[]) {
  const rows = page.locator("tr[data-delivery]");
  await expect(page.locator('section[aria-labelledby="deliveries-heading"]')).toHaveAttribute("aria-busy", "false");
  await expect(rows).toHaveCount(deliveries.length);
  for (const [index, item] of deliveries.entries()) {
    await expect(rows.nth(index).locator("th, td")).toHaveText([
      `${item.scheduleId} at ${item.runAt}`, item.target, item.status, String(item.attempts.length), lastResponse(item),
      item.nextAttemptAt ?? `None, ended at ${item.completedAt}`]);
  }
}

test("An operator sees each schedule with its missed and late runs, its runs, and each delivery, by keyboard",
  async ({ page, request, policyViolations }) => {
    void policyViolations;
    const schedules = await read<Schemas["ScheduleList"]>(request, "/api/v1/schedules", "on-call");
    const deliveries = await read<Schemas["WebhookDeliveryPage"]>(request, "/api/v1/operator/deliveries", "on-call");
    const failed = await read<Schemas["WebhookDeliveryPage"]>(request, "/api/v1/operator/deliveries?status=failed", "on-call");
    const runs = await read<Schemas["ScheduleRunPage"]>(request, `/api/v1/schedules/${policies.schedule}/runs`, "on-call");
    const hourly = schedules.items.find((item) => item.schedule.scheduleId === policies.schedule)!;
    await signInLocally(page, "on-call", policiesService);
    await press(page, page.getByRole("navigation", { name: "Screens" }).getByRole("link", { name: "Operations" }));
    await heading(page, "Operations");

    await expect(page.locator("tr[data-schedule]")).toHaveCount(2);
    await expect(page.locator(`tr[data-schedule="${policies.schedule}"]`).locator("th, td")).toHaveText([
      `${policies.schedule}, revision 1`,
      "production, every 1 hour from 2026-11-23T11:00:00Z, each reading the 1 hour before its run",
      `None, closed from ${hourly.closed!.effectiveAt}`,
      `${hourly.lastRun!.runAt}: issued, late: the report. ${policies.policy} fails`,
      "1 missed, 0 failed, 1 late",
    ]);
    await expect(page.locator(`tr[data-schedule="${policies.later}"]`).locator("th, td")).toHaveText([
      `${policies.later}, revision 1`,
      "production, every 7 days from 2099-01-05T06:00:00Z, each reading the 7 days before its run",
      "2099-01-05T06:00:00Z", "None yet", "0 missed, 0 failed, 0 late",
    ]);
    // Two runs each notified a target that delivered, one after a refused attempt, and one the configuration lacks.
    await expectDeliveries(page, deliveries.items);
    expect(deliveries.items.map((item) => `${item.runAt.slice(11, 16)} ${item.target} ${item.status} ${item.attempts.length}`)
      .sort()).toEqual(["11:00 governance delivered 1", "11:00 security failed 1", "13:00 governance delivered 2",
      "13:00 security failed 1"]);
    // The receiver verified every attempt's signature with code of its own. A retry resends the webhook's ID.
    expect(policies.received.map((item) => item.signed)).toEqual([true, true, true]);
    expect([...new Set(policies.received.map((item) => item.deliveryId))].sort()).toEqual(
      deliveries.items.filter((item) => item.target === "governance").map((item) => item.deliveryId).sort());
    await accessible(page);

    await choose(page, page.getByLabel("Status"), "failed");
    await expectDeliveries(page, failed.items);
    await expect(page.locator("tr[data-delivery]").first()).toContainText("The service's configuration has no such target");
    await accessible(page);

    await press(page, page.getByRole("link", { name: policies.schedule, exact: true }));
    await heading(page, "Schedule runs");
    const shown = page.locator("tr[data-run]");
    await expect(shown).toHaveCount(runs.items.length);
    for (const [index, run] of runs.items.entries()) {
      await expect(shown.nth(index)).toHaveAttribute("data-status", run.status);
      await expect(shown.nth(index).locator("th")).toHaveText(`${run.runAt}, revision ${run.revision}`);
    }
    expect(runs.items.map((run) => [run.runAt.slice(11, 16), run.status, Boolean(run.late)])).toEqual([
      ["13:00", "issued", true], ["12:00", "missed", false], ["11:00", "issued", false]]);
    await expect(shown.first()).toContainText("1 new, 0 changed and 0 withdrawn findings. 1 run missed and 1 late.");
    await accessible(page);

    // The late run counts itself among the late runs since the previous report. Its report has the results it stored.
    await press(page, shown.first().getByRole("link", { name: "the report" }));
    await heading(page, "Report");
    await expect(page.getByTestId("policy-source")).toContainText(`Schedule ${policies.schedule} issued this report`);
  });

test("An operator without graph:read sees the deliveries, and why schedules aren't shown", async ({ page, request, policyViolations }) => {
  void policyViolations;
  const deliveries = await read<Schemas["WebhookDeliveryPage"]>(request, "/api/v1/operator/deliveries", "watcher");
  await signInLocally(page, "watcher", policiesService);
  await heading(page, "Operations");
  await expect(page.locator('section[aria-labelledby="schedules-heading"]')).toContainText(
    "Schedules are read under graph:read, which your grants don't include.");
  await expectDeliveries(page, deliveries.items);
  await accessible(page);
});
