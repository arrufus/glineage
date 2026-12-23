import { Fragment, useState } from "react";
import type { FindingRevision, IssuedReportSummary, Schemas } from "../api/client";
import { Failure, Field, Loading, Receipt, Receipts, ShowMore, useApi, usePages, useShownMark, words } from "../components";
import { FINDING_CODES } from "../findings";
import { AttributeChecks, ClassificationSection, classificationLabel, SchemaChecks } from "./contracts";
import { Link, query, useNavigate, withQuery } from "../routing";
import { DatasetLink, EndpointLink } from "./registers";
import { DraftAgreement } from "./stewardship";
import { PolicySection } from "./policies";

export type Report = Schemas["Report"];
export type Row = Report["rows"][number];
export type ReportSource = { kind: "issued"; reportId: string } | { kind: "preview"; request: Record<string, string> };

export function edgeLabel(edge: Row["edge"]) {
  return `${edge.providerId} → ${edge.consumerId}`;
}

function sourcePath(source: ReportSource, finding?: string | null) {
  if (source.kind === "issued") return withQuery(`/api/v1/reports/${source.reportId}`, { finding });
  return withQuery("/api/v1/reports/preview", { finding });
}

function previewRequest(source: ReportSource) {
  if (source.kind !== "preview") return undefined;
  const { lookbackSeconds, ...rest } = source.request;
  return { method: "POST", body: JSON.stringify(lookbackSeconds ? { ...rest, lookbackSeconds: Number(lookbackSeconds) } : rest) };
}

export function useReport(source: ReportSource, finding?: string | null) {
  return useApi<Report>(sourcePath(source, finding), previewRequest(source));
}

export function reportPath(source: ReportSource, suffix = "") {
  return source.kind === "issued"
    ? `/reports/${source.reportId}${suffix}`
    : withQuery(`/preview${suffix}`, source.request);
}

export function previewSource(): ReportSource {
  const request: Record<string, string> = {};
  for (const name of ["reportEnd", "environment", "lookbackSeconds"]) {
    const value = query(name);
    if (value) request[name] = value;
  }
  return { kind: "preview", request };
}

export function ReportList() {
  const reportEnd = query("reportEnd");
  const pages = usePages<IssuedReportSummary>(withQuery("/api/v1/reports", { reportEnd }));
  return (
    <>
      <PreviewForm />
      <h2>Issued reports{reportEnd ? ` for the report end ${reportEnd}` : ""}</h2>
      {reportEnd && <p><Link to="/reports">Show every issued report</Link></p>}
      {pages.error ? <Failure message={pages.error} /> : !pages.items ? <Loading what="issued reports" /> : !pages.items.length ? (
        <p>No reports have been issued yet.</p>
      ) : (
        <>
        <table>
          <caption>Newest first, at checkpoint {pages.checkpoint}</caption>
          <thead>
            <tr>
              <th scope="col">Report end</th>
              <th scope="col">Environment</th>
              <th scope="col">Rule version</th>
              <th scope="col">Issued</th>
              <th scope="col">Primary findings</th>
            </tr>
          </thead>
          <tbody>
            {pages.items.map((item) => (
              <tr key={item.reportId}>
                <td><Link to={`/reports/${item.reportId}`}>{item.reportEnd}</Link></td>
                <td>{item.environment}</td>
                <td>{item.ruleVersion}</td>
                <td>{item.issuedAt} by {item.issuedBy}</td>
                <td>
                  {FINDING_CODES.filter((code) => item.findingCounts.byPrimary[code])
                    .map((code) => `${item.findingCounts.byPrimary[code]} ${words(code)}`).join(", ") || "None"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <ShowMore pages={pages} what="reports" />
        </>
      )}
    </>
  );
}

function PreviewForm() {
  const navigate = useNavigate();
  const [reportEnd, setReportEnd] = useState("");
  const [environment, setEnvironment] = useState("");
  const [lookbackSeconds, setLookback] = useState("");
  return (
    <form
      className="inline-form"
      aria-labelledby="preview-heading"
      onSubmit={(event) => {
        event.preventDefault();
        navigate(withQuery("/preview", { reportEnd, environment, lookbackSeconds }));
      }}
    >
      <h2 id="preview-heading">Preview a report</h2>
      <label>
        Report end <input value={reportEnd} onChange={(event) => setReportEnd(event.target.value)}
          placeholder="2026-11-23T12:00:00Z" aria-describedby="report-end-help" />
      </label>
      <span id="report-end-help" className="help">An RFC 3339 time. Leave it empty for now.</span>
      <label>
        Environment <input value={environment} onChange={(event) => setEnvironment(event.target.value)}
          placeholder="production" />
      </label>
      <label>
        Lookback in seconds <input value={lookbackSeconds} onChange={(event) => setLookback(event.target.value)}
          inputMode="numeric" pattern="[1-9][0-9]*" placeholder="604800" />
      </label>
      <button type="submit">Preview</button>
    </form>
  );
}

export function ReportOverview({ source }: { source: ReportSource }) {
  const [finding, setFinding] = useState("");
  const [environment, setEnvironment] = useState("");
  // The filter by finding is the API's own, so the rows shown are the API's for that filter.
  const { data, error, pending, refreshing } = useReport(source, finding || null);
  useShownMark("glineage:report-shown", Boolean(data));
  if (error) return <Failure message={error} />;
  if (!data) return <Loading what="the report" pending={pending} />;
  const environments = [...new Set(data.rows.flatMap((row) => [row.edge.providerEnvironment, row.edge.consumerEnvironment]))]
    .filter((item): item is string => Boolean(item)).sort();
  const rows = environment
    ? data.rows.filter((row) => row.edge.providerEnvironment === environment || row.edge.consumerEnvironment === environment)
    : data.rows;
  const counts = data.findingCounts;
  return (
    <>
      <dl className="facts">
        <Field label="Report end">{data.reportEnd}</Field>
        <Field label="Environment">{data.request.environment}</Field>
        <Field label="Checkpoint">{data.checkpoint}</Field>
        <Field label="Rule version">{data.ruleVersion}</Field>
        {source.kind === "issued" ? (
          <Field label="Issued">{data.issuedAt} · report <code>{data.reportId}</code></Field>
        ) : (
          <Field label="Status">Preview, not issued</Field>
        )}
      </dl>
      <p>
        <Link to={reportPath(source, "/graph")}>Show this report as a graph</Link>
        {source.kind === "issued" && (
          <> · <Link to={withQuery("/reports", { reportEnd: data.reportEnd })}>Other reports for this report end</Link></>
        )}
      </p>
      <section aria-labelledby="coverage-heading">
        <h2 id="coverage-heading">Coverage</h2>
        {data.coverage.lowEdgeCoverage && <p className="warning"><strong>Low edge coverage.</strong> Too few edges are instrumented or harvested to read silence as absence.</p>}
        <table>
          <thead>
            <tr>
              <th scope="col">Of</th>
              <th scope="col">Total</th>
              <th scope="col">Instrumented</th>
              <th scope="col">Harvested</th>
              <th scope="col">Silent</th>
              <th scope="col">Unobserved</th>
            </tr>
          </thead>
          <tbody>
            {(["endpoints", "edges"] as const).map((group) => {
              const item = data.coverage[group];
              return (
                <tr key={group} data-coverage={group}>
                  <th scope="row">{group === "endpoints" ? "Endpoints" : "Edges"}</th>
                  <td>{item.total}</td>
                  <td>{item.instrumented}</td>
                  {/* Reports issued before harvesters have no harvested count. */}
                  <td>{item.harvested ?? 0}</td>
                  <td>{item.silent}</td>
                  <td>{item.unobserved}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </section>
      {(data.classificationScale || data.offListLabels?.length) && (
        <section aria-labelledby="scale-heading">
          <h2 id="scale-heading">Classification</h2>
          {data.classificationScale && (
            <p data-testid="classification-list">
              Rows rank by this list, most sensitive first. Lowest first, it is: {data.classificationScale.labels.join(", ")}.
            </p>
          )}
          {data.offListLabels?.length ? (
            <p className="warning" data-testid="off-list">
              <strong>Labels not on the list:</strong> {data.offListLabels.join(", ")}. They rank above the whole list until it
              includes them.
            </p>
          ) : null}
        </section>
      )}
      {counts && (
        <section aria-labelledby="counts-heading">
          <h2 id="counts-heading">Findings</h2>
          <table>
            <caption>{counts.rows} rows and {counts.agreementResults} agreement results. {counts.withoutFinding} have no finding.</caption>
            <thead>
              <tr>
                <th scope="col">Finding</th>
                <th scope="col">Primary on</th>
                <th scope="col">Listed on</th>
              </tr>
            </thead>
            <tbody>
              {FINDING_CODES.filter((code) => counts.byCode[code]).map((code) => (
                <tr key={code} data-finding={code}>
                  <th scope="row">{words(code)}</th>
                  <td>{counts.byPrimary[code]}</td>
                  <td>{counts.byCode[code]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      <PolicySection source={source} report={data} />
      <section aria-labelledby="rows-heading" aria-busy={refreshing ? "true" : "false"}>
        <h2 id="rows-heading">Edges</h2>
        <div className="filters">
          <label>
            Environment{" "}
            <select value={environment} onChange={(event) => setEnvironment(event.target.value)}>
              <option value="">All</option>
              {environments.map((item) => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>
          <label>
            Finding{" "}
            <select value={finding} onChange={(event) => setFinding(event.target.value)}>
              <option value="">All</option>
              {FINDING_CODES.map((code) => <option key={code} value={code}>{words(code)}</option>)}
            </select>
          </label>
        </div>
        <p aria-live="polite" className="help">{refreshing ? "Updating the edges…" : ""}</p>
        <RowTable rows={rows} source={source} />
        {data.agreementFindings?.length ? (
          <>
            <h3>Agreements with no edge in this report</h3>
            <ul>
              {data.agreementFindings.map((item) => (
                <li key={item.agreement.agreementId}>
                  <Link to={`/agreements/${encodeURIComponent(item.agreement.agreementId)}`}>{item.agreement.agreementId}</Link>
                  : {words(item.primary)}. {item.reason}
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </section>
    </>
  );
}

type EdgeName = Pick<Row["edge"], "providerId" | "consumerId" | "dataset">;

export function edgeQuery(edge: EdgeName) {
  return { provider: edge.providerId, consumer: edge.consumerId, namespace: edge.dataset.namespace, name: edge.dataset.name };
}

/** The page of one edge in a report, with its findings. */
export function edgeLink(source: ReportSource, edge: EdgeName) {
  return withQuery(reportPath(source, "/edge").split("?")[0], {
    ...(source.kind === "preview" ? source.request : {}), ...edgeQuery(edge),
  });
}

function RowTable({ rows, source }: { rows: Row[]; source: ReportSource }) {
  if (!rows.length) return <p>No edge matches these filters.</p>;
  return (
    <table>
      <caption>{rows.length} edges, most sensitive first</caption>
      <thead>
        <tr>
          <th scope="col">Edge</th>
          <th scope="col">Dataset</th>
          <th scope="col">Primary finding</th>
          <th scope="col">Reason</th>
          <th scope="col">Coverage</th>
          <th scope="col">Classification</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => {
          return (
            <tr key={`${edgeLabel(row.edge)} ${row.edge.dataset.namespace} ${row.edge.dataset.name}`} data-primary={row.primary ?? "none"}>
              <td><Link to={edgeLink(source, row.edge)}>{edgeLabel(row.edge)}</Link></td>
              <td>{row.edge.dataset.namespace} / {row.edge.dataset.name}</td>
              <td>{words(row.primary)}</td>
              <td>{row.findingDetails?.find((detail) => detail.code === row.primary)?.reason ?? ""}</td>
              <td>{row.coverage.level}</td>
              <td>{classificationCell(row)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** A summary's reads, such as "10,000 reads between 10:00 and 11:00". A single delivery has no count. */
function reads(item: Schemas["ObservationAssessment"]) {
  if (!item.readCount) return "not summarized";
  const count = `${item.readCount.toLocaleString("en")} ${item.readCount === 1 ? "read" : "reads"}`;
  const period = item.reportedPeriods?.length === 1 ? item.reportedPeriods[0] : undefined;
  return period ? `${count} between ${period.start} and ${period.end}` : count;
}

/** A row's classification, with a note of any claim that differs from it or can't be checked. */
function classificationCell(row: Row) {
  const claims = row.classificationClaims ?? [];
  const differ = claims.filter((claim) => claim.status === "differs").length;
  const unverifiable = claims.filter((claim) => claim.status === "unverifiable").length;
  const notes = [
    differ ? `${differ} ${differ === 1 ? "claim differs" : "claims differ"}` : "",
    unverifiable ? `${unverifiable} ${unverifiable === 1 ? "claim" : "claims"} can't be checked` : "",
  ].filter(Boolean);
  return (
    <>
      {classificationLabel(row.classification)}
      {notes.map((note) => <Fragment key={note}>{" · "}<span className="flag">{note}</span></Fragment>)}
    </>
  );
}

export function EdgeDetail({ source }: { source: ReportSource }) {
  const { data, error, pending } = useReport(source);
  useShownMark("glineage:edge-shown", Boolean(data));
  if (error) return <Failure message={error} />;
  if (!data) return <Loading what="the report" pending={pending} />;
  const wanted = { provider: query("provider"), consumer: query("consumer"), namespace: query("namespace"), name: query("name") };
  const row = data.rows.find((item) => JSON.stringify(edgeQuery(item.edge)) === JSON.stringify(wanted));
  if (!row) return <p>This report has no such edge. <Link to={reportPath(source)}>Back to the report</Link></p>;
  const coverage = row.coverage;
  return (
    <>
      <p><Link to={reportPath(source)}>Back to the report through {data.reportEnd}</Link></p>
      <dl className="facts">
        <Field label="Edge"><EndpointLink id={row.edge.providerId} /> → <EndpointLink id={row.edge.consumerId} /></Field>
        <Field label="Dataset"><DatasetLink dataset={row.edge.dataset} providerId={row.edge.providerId} />, with
          everyone who reads it</Field>
        <Field label="Window">{row.window.start} to {row.window.end}</Field>
        <Field label="Agreement">
          {row.activeAgreement ? (
            <Link to={`/agreements/${encodeURIComponent(row.activeAgreement.agreementId)}`}>
              {row.activeAgreement.agreementId} revision {row.activeAgreement.revisionId}
            </Link>
          ) : "No active agreement"}
        </Field>
      </dl>
      <section aria-labelledby="findings-heading">
        <h2 id="findings-heading">Findings</h2>
        {row.findingDetails?.length ? (
          <ul className="findings">
            {row.findingDetails.map((detail) => (
              <li key={detail.code} data-finding={detail.code}>
                <strong>{words(detail.code)}</strong>: {detail.reason}
                {detail.reasonCode ? ` (${words(detail.reasonCode)})` : ""}
                <br />
                Evidence: <Receipts ids={detail.evidenceReceipts} />
                {detail.id && <> · <Link to={`/findings/${detail.id}`}>History of this finding</Link></>}
              </li>
            ))}
          </ul>
        ) : <p>No finding.</p>}
      </section>
      {source.kind === "issued" && <DraftAgreement reportId={source.reportId} row={row} />}
      <SchemaChecks row={row} />
      <AttributeChecks row={row} />
      <ClassificationSection row={row} />
      <section aria-labelledby="coverage-detail">
        <h2 id="coverage-detail">Coverage</h2>
        <dl className="facts">
          <Field label="Level">{coverage.level}</Field>
          <Field label="Reason">{coverage.reason}</Field>
          {coverage.scopeId && <Field label="Scope">{coverage.scopeId}</Field>}
          {coverage.through && <Field label="Complete through">{coverage.through}</Field>}
          {coverage.pending && <Field label="Pending">{coverage.pending.start} to {coverage.pending.end}</Field>}
          {coverage.latestSignal && <Field label="Latest signal">{coverage.latestSignal}</Field>}
        </dl>
        {coverage.interruptions?.length ? (
          <table>
            <caption>Interruptions to checkpoint coverage</caption>
            <thead>
              <tr>
                <th scope="col">Code</th>
                <th scope="col">Scope</th>
                <th scope="col">When</th>
                <th scope="col">Receipt</th>
              </tr>
            </thead>
            <tbody>
              {coverage.interruptions.map((item) => (
                <tr key={item.receiptId} data-interruption={item.code}>
                  <td>{words(item.code)}</td>
                  <td>{item.scopeId}</td>
                  <td>{item.interval ? `${item.interval.start} to ${item.interval.end}` : item.eventTime}</td>
                  <td><Receipt id={item.receiptId} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </section>
      <section aria-labelledby="observations-heading">
        <h2 id="observations-heading">Observations</h2>
        {row.observations?.length ? (
          <table>
            <thead>
              <tr>
                <th scope="col">Event time</th>
                <th scope="col">Run</th>
                <th scope="col">Authority</th>
                <th scope="col">Claim</th>
                <th scope="col">Reads</th>
                <th scope="col">Evidence</th>
              </tr>
            </thead>
            <tbody>
              {row.observations.map((item) => (
                <tr key={`${item.runId} ${item.eventTime}`}>
                  <td>{item.eventTime}</td>
                  <td><code>{item.runId}</code></td>
                  <td>{item.authority}</td>
                  <td>{item.claimStatus}</td>
                  <td data-reads={item.readCount ?? "none"}>{reads(item)}</td>
                  <td><Receipts ids={item.evidenceReceipts} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p>No observation in the window.</p>}
      </section>
      {[["Cadence checks", row.cadenceChecks], ["Volume checks", row.volumeChecks]].map(([title, checks]) =>
        Array.isArray(checks) && checks.length ? (
          <section key={title as string} aria-label={title as string}>
            <h2>{title as string}</h2>
            <ul>
              {(checks as Schemas["MovementCheck"][]).map((check, index) => (
                <li key={index} data-check={check.status}>
                  {check.eventTime ?? "In the window"}: {words(check.status)}
                  {check.reasonCode ? ` (${words(check.reasonCode)})` : ""}
                  {check.measured !== undefined && <>. Measured {check.measured} {check.unit}, allowed {check.effectiveMin ?? check.min ?? 0} to {check.effectiveMax ?? check.max ?? "any"}</>}
                  {check.elapsedSeconds !== undefined && <>. {check.elapsedSeconds} seconds since the previous delivery, at most {check.maximumSeconds}</>}
                  {check.measurementReceiptId && <> · <Receipt id={check.measurementReceiptId} /></>}
                </li>
              ))}
            </ul>
          </section>
        ) : null)}
    </>
  );
}

export function FindingHistory({ findingId }: { findingId: string }) {
  const { data: revisions, error } = useApi<FindingRevision[]>(`/api/v1/findings/${findingId}`);
  if (error) return <Failure message={error} />;
  if (!revisions) return <Loading what="the finding's history" />;
  return (
    <ol className="history">
      {revisions.map((item) => (
        <li key={item.id} data-status={item.status}>
          <strong>{item.status}</strong> as {words(item.code)} in{" "}
          <Link to={`/reports/${item.reportId}`}>report {item.reportId.slice(0, 8)}</Link>
          {item.reason ? `: ${item.reason}` : ""}
          {item.id === findingId ? " (this revision)" : ""}
        </li>
      ))}
    </ol>
  );
}

export function EvidenceView({ receiptId }: { receiptId: string }) {
  const { data, error } = useApi<Record<string, unknown>>(`/api/v1/evidence/${receiptId}`);
  if (error) return <Failure message={error} />;
  if (!data) return <Loading what="the evidence" />;
  return (
    <>
      <p>The normalized record GLineage keeps for receipt <code>{receiptId}</code>.</p>
      <pre className="document" tabIndex={0} aria-label="Normalized evidence">{JSON.stringify(data, null, 2)}</pre>
    </>
  );
}
