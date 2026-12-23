import { useCallback, useEffect, useState } from "react";
import type { Schemas } from "../api/client";
import { Failure, Loading, ShowMore, useApi, usePages, useShownMark, words } from "../components";
import { Link, withQuery } from "../routing";
import { edgeLink, type Report, type ReportSource } from "./reports";

type Result = Schemas["PolicyCheckResult"];
type Stored = Schemas["ReportPolicyResults"]["results"][number];
type Unchecked = Exclude<Stored, Result>;
type Rule = Schemas["PolicyRuleResult"];
type Item = Schemas["PolicyResultItem"];
type EdgeItem = Extract<Item, { edge: unknown }>;
type PinItem = Extract<Item, { contract: unknown }>;
type ScheduleItem = Schemas["ScheduleList"]["items"][number];
type Run = Schemas["ScheduleRun"];
type Delivery = Schemas["WebhookDelivery"];

const plural = (count: number, one: string, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;

/** A period in the largest whole unit: 86400 seconds reads "1 day". */
export function duration(seconds: number) {
  for (const [size, unit] of [[86400, "day"], [3600, "hour"], [60, "minute"]] as const) {
    if (seconds % size === 0) return plural(seconds / size, unit);
  }
  return plural(seconds, "second");
}

/** The report overview's policies. A scheduled report shows what its run stored and sent. Any other issued report, and
 * a preview, shows the policies that apply to its environment, checked when the page opens. */
export function PolicySection({ source, report }: { source: ReportSource; report: Report }) {
  return (
    <section aria-labelledby="policies-heading" data-testid="policies">
      <h2 id="policies-heading">Policies</h2>
      {source.kind === "issued" ? <IssuedPolicies source={source} /> : <PreviewPolicies source={source} report={report} />}
    </section>
  );
}

function IssuedPolicies({ source }: { source: Extract<ReportSource, { kind: "issued" }> }) {
  const { data, error } = useApi<Schemas["ReportPolicyResults"]>(`/api/v1/reports/${source.reportId}/policies`);
  useShownMark("glineage:policies-shown", Boolean(data));
  if (error) return <Failure message={error} />;
  if (!data) return <Loading what="the policy results" />;
  const scheduled = data.source === "schedule";
  return (
    <>
      <p data-testid="policy-source">
        {scheduled ? (
          <>Schedule <Link to={`/schedules/${encodeURIComponent(data.scheduleId!)}`}>{data.scheduleId}</Link> issued
            this report for its run at {data.runAt}. These are the results its run stored and sent.</>
        ) : (
          <>No schedule issued this report, so the policies that apply to its environment were checked when this page
            opened, at checkpoint {data.checkpoint}.</>
        )}
      </p>
      {data.results.length ? data.results.map((result) => (
        "error" in result
          ? <UncheckedPolicy key={result.policyId} result={result as Unchecked} />
          : <PolicyResult key={(result as Result).policy.policyId} result={result as Result} source={source} />
      )) : <p>{scheduled ? "The schedule checks no policy." : "No policy applies to this report's environment."}</p>}
    </>
  );
}

function PreviewPolicies({ source, report }: { source: ReportSource; report: Report }) {
  const environment = report.request.environment;
  const { data, error } = useApi<Schemas["PolicyList"]>(withQuery("/api/v1/policies", { environment }));
  // The section is shown once every policy's check has answered.
  const [answered, setAnswered] = useState<string[]>([]);
  const answer = useCallback((policyId: string) => setAnswered((previous) =>
    previous.includes(policyId) ? previous : [...previous, policyId]), []);
  useShownMark("glineage:policies-shown", Boolean(data && answered.length >= data.items.length));
  if (error) return <Failure message={error} />;
  if (!data) return <Loading what="the policies that apply" />;
  if (!data.items.length) return <p>No policy applies to {environment}.</p>;
  // The same request the page read, at least at its checkpoint, so each check reads the report shown.
  const preview = {
    reportEnd: report.reportEnd, ...(environment ? { environment } : {}),
    ...(report.request.lookbackSeconds ? { lookbackSeconds: report.request.lookbackSeconds } : {}),
    minCheckpoint: report.checkpoint,
  };
  return (
    <>
      <p data-testid="policy-source">A preview isn't issued, so the policies that apply to {environment} were checked
        against it when this page opened.</p>
      {data.items.map((item) => (
        <PreviewCheck key={item.document.policyId} policyId={item.document.policyId}
          policyVersion={item.document.policyVersion} preview={preview} source={source} onAnswer={answer} />
      ))}
    </>
  );
}

function PreviewCheck({ policyId, policyVersion, preview, source, onAnswer }: { policyId: string; policyVersion: number;
  preview: Record<string, unknown>; source: ReportSource; onAnswer: (policyId: string) => void }) {
  const body = JSON.stringify({ policyId, policyVersion, preview });
  const { data, error, pending } = useApi<Result>("/api/v1/policy-checks", { method: "POST", body });
  useEffect(() => {
    if (data || error) onAnswer(policyId);
  }, [data, error, onAnswer, policyId]);
  if (error) return <UncheckedPolicy result={{ policyId, policyVersion, error: { code: "error", message: error } }} />;
  if (!data) return <Loading what={`policy ${policyId}`} pending={pending} />;
  return <PolicyResult result={data} source={source} />;
}

function UncheckedPolicy({ result }: { result: Unchecked }) {
  const id = `policy-${result.policyId}`;
  return (
    <section className="check" aria-labelledby={id} data-policy={result.policyId} data-outcome="error">
      <h3 id={id}>Policy {result.policyId}{result.policyVersion ? ` version ${result.policyVersion}` : ""}: not checked</h3>
      <p>{result.error.message}</p>
    </section>
  );
}

function PolicyResult({ result, source }: { result: Result; source: ReportSource }) {
  const { policy, counts, outcome, rules } = result;
  const id = `policy-${policy.policyId}`;
  const shown = rules.filter((rule) => rule.result !== "pass" && rule.items.length);
  return (
    <section className="check" aria-labelledby={id} data-policy={policy.policyId} data-outcome={outcome}>
      <h3 id={id}>{policy.title}: {outcome === "pass" ? "passes" : <span className="flag">fails</span>}</h3>
      <p>
        Policy {policy.policyId} version {policy.policyVersion}{policy.source === "inline" ? ", as sent" : ""}.{" "}
        {plural(counts.pass, "rule")} {counts.pass === 1 ? "passes" : "pass"}, {counts.fail} {counts.fail === 1 ? "fails" : "fail"}
        {" "}and {counts.unknown} {counts.unknown === 1 ? "is" : "are"} unknown. An unknown rule{" "}
        {policy.unknown === "fail" ? "fails" : "doesn't fail"} this policy.
      </p>
      <table>
        <caption>Each rule's result against the report at checkpoint {result.report.checkpoint}</caption>
        <thead>
          <tr>
            <th scope="col">Rule</th>
            <th scope="col">Kind</th>
            <th scope="col">Result</th>
            <th scope="col">Reason</th>
          </tr>
        </thead>
        <tbody>
          {rules.map((rule) => (
            <tr key={rule.ruleId} data-rule={rule.ruleId} data-result={rule.result}>
              <th scope="row">{rule.ruleId}</th>
              <td>{words(rule.kind)}</td>
              <td>{rule.result === "pass" ? "pass" : <strong>{rule.result}</strong>}</td>
              <td>{rule.reason}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {shown.map((rule) => <RuleItems key={rule.ruleId} rule={rule} policyId={policy.policyId} source={source} />)}
    </section>
  );
}

/** What a failed or unknown rule found: rows link to their edge, agreements to their history. */
function RuleItems({ rule, policyId, source }: { rule: Rule; policyId: string; source: ReportSource }) {
  const id = `items-${policyId}-${rule.ruleId}`;
  return (
    <div data-items={rule.ruleId}>
      <h4 id={id}>
        Why {rule.ruleId} is {rule.result}: {plural(rule.itemCount, "item")}
        {rule.items.length < rule.itemCount ? `, the first ${rule.items.length} shown` : ""}
      </h4>
      <ul aria-labelledby={id}>
        {rule.items.map((item, index) => <li key={index}><ItemText item={item} source={source} /></li>)}
      </ul>
    </div>
  );
}

function AgreementLink({ id }: { id: string }) {
  return <Link to={`/agreements/${encodeURIComponent(id)}`}>agreement {id}</Link>;
}

function ItemText({ item, source }: { item: Item; source: ReportSource }) {
  if ("edge" in item) {
    const row = item as EdgeItem;
    const notes = [
      row.classification ? `classified ${row.classification}` : "",
      ...(row.codes?.length ? row.codes : row.primary ? [row.primary] : []).map(words),
      `coverage ${row.coverage.level}${row.coverage.reasonCode ? ` (${words(row.coverage.reasonCode)})` : ""}`,
    ].filter(Boolean);
    return (
      <>
        <Link to={edgeLink(source, row.edge)}>{row.edge.providerId} → {row.edge.consumerId}</Link>,{" "}
        {row.edge.dataset.namespace} / {row.edge.dataset.name}: {notes.join("; ")}
      </>
    );
  }
  if ("contract" in item) {
    const pin = item as PinItem;
    return (
      <>
        <AgreementLink id={pin.agreement.agreementId} /> pins {pin.contract.type} {pin.contract.id} version{" "}
        {pin.contract.version}, superseded at {pin.supersededAt}, {plural(pin.daysSuperseded, "day")} before the report end
      </>
    );
  }
  return <><AgreementLink id={item.agreement.agreementId} />: {item.codes.map(words).join(", ")}</>;
}

/** A run in a few words: its status, and for an issued run, its report and its policies' outcomes. */
function RunSummary({ run }: { run: Run }) {
  if (run.status !== "issued") {
    return <>{run.status}{run.error ? `: ${run.error.message}` : ""}</>;
  }
  const outcomes = (run.policies ?? []).map((item) => `${item.policyId} ${item.error ? "not checked" : item.outcome === "pass" ? "passes" : "fails"}`);
  return (
    <>
      issued{run.late ? <>, <span className="flag">late</span></> : ""}: <Link to={`/reports/${run.reportId}`}>the report</Link>
      {outcomes.length ? `. ${outcomes.join(", ")}` : ""}
    </>
  );
}

/** The operations screen's schedules, each with its next run, its last outcome and its missed, failed and late runs. */
export function Schedules() {
  const { data, error } = useApi<Schemas["ScheduleList"]>("/api/v1/schedules");
  useShownMark("glineage:schedules-shown", Boolean(data));
  return (
    <section aria-labelledby="schedules-heading">
      <h2 id="schedules-heading">Schedules</h2>
      {error ? <Failure message={error} /> : !data ? <Loading what="schedules" /> : !data.items.length ? (
        <p>No schedule is registered.</p>
      ) : (
        <table>
          <caption>Each schedule's current revision</caption>
          <thead>
            <tr>
              <th scope="col">Schedule</th>
              <th scope="col">Reports</th>
              <th scope="col">Next run</th>
              <th scope="col">Last run</th>
              <th scope="col">Missed, failed and late</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((item) => <ScheduleRow key={item.schedule.scheduleId} item={item} />)}
          </tbody>
        </table>
      )}
    </section>
  );
}

function ScheduleRow({ item }: { item: ScheduleItem }) {
  const { schedule, runCounts, lastRun } = item;
  return (
    <tr data-schedule={schedule.scheduleId}>
      <th scope="row">
        <Link to={`/schedules/${encodeURIComponent(schedule.scheduleId)}`}>{schedule.scheduleId}</Link>, revision{" "}
        {schedule.revision}
      </th>
      <td>
        {schedule.environment}, every {duration(schedule.intervalSeconds)} from {schedule.startsAt}, each reading{" "}
        {schedule.lookbackSeconds ? `the ${duration(schedule.lookbackSeconds)} before its run` : "the default period"}
      </td>
      <td>{item.nextRunAt ?? (item.closed ? `None, closed from ${item.closed.effectiveAt}` : "None")}</td>
      <td>{lastRun ? <>{lastRun.runAt}: <RunSummary run={lastRun} /></> : "None yet"}</td>
      <td>{runCounts.missed} missed, {runCounts.failed} failed, {runCounts.late} late</td>
    </tr>
  );
}

/** A schedule's runs, newest first. */
export function ScheduleRuns({ scheduleId }: { scheduleId: string }) {
  const pages = usePages<Run, Schemas["ScheduleRunPage"]>(`/api/v1/schedules/${encodeURIComponent(scheduleId)}/runs`);
  useShownMark("glineage:runs-shown", Boolean(pages.items));
  return (
    <>
      <p>Every run of schedule {scheduleId}, newest first. <Link to="/operations">Back to operations</Link></p>
      {pages.error ? <Failure message={pages.error} /> : !pages.items ? <Loading what="the runs" /> : !pages.items.length ? (
        <p>The schedule has no run yet.</p>
      ) : (
        <>
          <table>
            <caption>Runs of {scheduleId}</caption>
            <thead>
              <tr>
                <th scope="col">Run</th>
                <th scope="col">Outcome</th>
                <th scope="col">Issued</th>
                <th scope="col">Since the previous report</th>
              </tr>
            </thead>
            <tbody>
              {pages.items.map((run) => (
                <tr key={run.runAt} data-run={run.runAt} data-status={run.status}>
                  <th scope="row">{run.runAt}, revision {run.revision}</th>
                  <td><RunSummary run={run} /></td>
                  <td>
                    {run.issuedAt
                      ? `${run.issuedAt}, ${Math.round(run.delaySeconds ?? 0)} s after it fell due at ${run.dueAt}`
                      : `Due at ${run.dueAt}`}
                  </td>
                  <td>
                    {run.changes
                      ? `${run.changes.new} new, ${run.changes.changed} changed and ${run.changes.withdrawn} withdrawn findings. `
                        + `${plural(run.missedRuns ?? 0, "run")} missed and ${run.lateRuns ?? 0} late.`
                      : ""}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <ShowMore pages={pages} what="runs" />
        </>
      )}
    </>
  );
}

const DELIVERY_STATUSES = ["pending", "delivered", "failed", "gone"];

function lastResponse(delivery: Delivery) {
  const last = delivery.attempts.at(-1);
  if (!last) return "None yet";
  const took = last.durationMs === undefined ? "" : ` after ${last.durationMs} ms`;
  if (last.error) return `${last.error.message}${took}`;
  return `HTTP ${last.status}${took}`;
}

/** The operations screen's webhook deliveries, newest first, each with its attempts and what happens next. */
export function Deliveries() {
  const [status, setStatus] = useState("");
  const pages = usePages<Delivery, Schemas["WebhookDeliveryPage"]>(withQuery("/api/v1/operator/deliveries", { status }));
  useShownMark("glineage:deliveries-shown", Boolean(pages.items));
  return (
    <section aria-labelledby="deliveries-heading" aria-busy={pages.refreshing ? "true" : "false"}>
      <h2 id="deliveries-heading">Webhook deliveries</h2>
      <div className="filters">
        <label>
          Status{" "}
          <select value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="">Any</option>
            {DELIVERY_STATUSES.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>
      </div>
      {pages.error ? <Failure message={pages.error} /> : !pages.items ? <Loading what="deliveries" /> : !pages.items.length ? (
        <p>No delivery matches.</p>
      ) : (
        <>
          <table>
            <caption>Newest first. Each schedule run sends one delivery to each of its targets.</caption>
            <thead>
              <tr>
                <th scope="col">Run</th>
                <th scope="col">Target</th>
                <th scope="col">Status</th>
                <th scope="col">Attempts</th>
                <th scope="col">Last response</th>
                <th scope="col">Next attempt</th>
              </tr>
            </thead>
            <tbody>
              {pages.items.map((item) => (
                <tr key={item.deliveryId} data-delivery={item.deliveryId} data-status={item.status}>
                  <th scope="row">{item.scheduleId} at {item.runAt}</th>
                  <td>{item.target}</td>
                  <td>{item.status === "failed" || item.status === "gone" ? <strong>{item.status}</strong> : item.status}</td>
                  <td>{item.attempts.length}</td>
                  <td>{lastResponse(item)}</td>
                  <td>{item.nextAttemptAt ?? (item.completedAt ? `None, ended at ${item.completedAt}` : "None")}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <ShowMore pages={pages} what="deliveries" />
        </>
      )}
    </section>
  );
}
