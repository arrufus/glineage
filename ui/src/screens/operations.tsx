import { useState } from "react";
import { api, ApiError, type Returned, type Schemas } from "../api/client";
import { Failure, Field, Loading, Receipt, ShowMore, useApi, usePages, words } from "../components";
import { Link, query, useGrant, useNavigate, withQuery } from "../routing";
import { type Sent, SentPanel, sentCheckpoint } from "../writes";
import { DatasetLink, EndpointLink } from "./registers";
import { Deliveries, Schedules } from "./policies";
import { DraftChanges, ProposeRevision, RevisionActions } from "./stewardship";

type AgreementItem = { agreementId: string; providerId: string; consumerId: string; status: string; revisions: number;
  revision: Schemas["AgreementRevision"] };
const STATUSES = ["proposed", "scheduled", "active", "suspended", "terminated", "expired", "superseded"];

export function AgreementList() {
  const [status, setStatus] = useState("");
  const pages = usePages<AgreementItem, { checkpoint: number; at: string; items: AgreementItem[]; cursor?: string }>(
    withQuery("/api/v1/agreements", { status }));
  return (
    <>
      <div className="filters">
        <label>Status <select value={status} onChange={(event) => setStatus(event.target.value)}>
          <option value="">Any</option>
          {STATUSES.map((item) => <option key={item} value={item}>{item}</option>)}
        </select></label>
      </div>
      {pages.error ? <Failure message={pages.error} /> : !pages.items ? <Loading what="agreements" /> : !pages.items.length ? (
        <p>No agreement matches.</p>
      ) : (
        <>
        <table>
          <caption>Agreements and their status at {pages.first?.at}</caption>
          <thead><tr><th scope="col">Agreement</th><th scope="col">Provider and consumer</th><th scope="col">Status</th>
            <th scope="col">Deciding revision</th><th scope="col">Purpose</th></tr></thead>
          <tbody>
            {pages.items.map((item) => (
              <tr key={item.agreementId}>
                <td><Link to={`/agreements/${encodeURIComponent(item.agreementId)}`}>{item.agreementId}</Link></td>
                <td>{item.providerId} → {item.consumerId}</td>
                <td>{item.status}</td>
                <td>{item.revision.revisionId} of {item.revisions}</td>
                <td>{item.revision.purpose}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <ShowMore pages={pages} what="agreements" />
        </>
      )}
    </>
  );
}


export function AgreementHistory({ agreementId }: { agreementId: string }) {
  const [sent, setSent] = useState<Sent | null>(null);
  // A link from a write or the awaiting screen names the checkpoint it read at, which this read must reach too.
  const asked = query("minCheckpoint");
  const minimum = sent ? sentCheckpoint(sent) : asked && /^\d+$/.test(asked) ? Number(asked) : null;
  // After a write, the page reads at the receipt's checkpoint, and shows a pending state until projection reaches it.
  const { data, error, pending } = useApi<Returned<"/api/v1/agreements/{agreementId}">>(withQuery(
    `/api/v1/agreements/${encodeURIComponent(agreementId)}`, { minCheckpoint: minimum === null ? null : String(minimum) }));
  // What was sent stays above the agreement while the page reads it again.
  const panel = sent && <SentPanel sent={sent} pending={!data || (minimum !== null && data.checkpoint < minimum)} />;
  if (error) return <>{panel}<Failure message={error} /></>;
  if (!data) return <>{panel}<Loading what="the agreement" pending={pending} /></>;
  return (
    <>
      {panel}
      <p>Revisions at checkpoint {data.checkpoint}. The provider's party is {data.providerPartyId ?? "not registered"},
        and the consumer's is {data.consumerPartyId ?? "not registered"}.</p>
      {data.revisions.map((revision) => {
        const record = revision;
        return (
          <section key={revision.revisionId} aria-labelledby={`revision-${revision.revisionId}`} data-revision={revision.revisionId}>
            <h2 id={`revision-${revision.revisionId}`}>Revision {revision.revisionId}: {revision.status}</h2>
            <dl className="facts">
              <Field label="Provider and consumer">
                <EndpointLink id={revision.providerId} /> → <EndpointLink id={revision.consumerId} />
              </Field>
              <Field label="Purpose">{record.purpose}</Field>
              <Field label="Datasets">
                {record.selectors?.map((item, index) => (
                  <span key={`${item.namespace} ${item.name}`}>
                    {index ? ", " : ""}
                    {/* A pattern names no one dataset, so only an exact name opens a dataset's page. */}
                    {item.name.includes("*") ? `${item.namespace} / ${item.name}`
                      : <DatasetLink dataset={item} providerId={revision.providerId} />}
                  </span>
                ))}
              </Field>
              <DraftChanges revision={revision} />
              {record.proposal && <Field label="Proposed">{record.proposal.receivedAt} by {record.proposal.subject} · <Receipt id={record.proposal.receiptId!} /></Field>}
              {record.activation && <Field label="Activated">effective {record.activation.effectiveAt}, by {record.activation.subject} · <Receipt id={record.activation.receiptId!} /></Field>}
              {record.closures?.map((item) => (
                <Field key={item.receiptId} label={`Closed: ${item.status}`}>effective {item.effectiveAt}, by {item.subject} · <Receipt id={item.receiptId!} /></Field>
              ))}
            </dl>
            <RevisionActions agreement={data} revision={revision} onSent={setSent} />
          </section>
        );
      })}
      {/* A new read starts the form afresh, so a sent revision's ID isn't offered again. */}
      <ProposeRevision key={data.checkpoint} agreement={data} onSent={setSent} />
    </>
  );
}

export function Operations() {
  const { data: status, error } = useApi<Schemas["OperatorStatus"]>("/api/v1/operator/status");
  // Schedules are read under graph:read, as reports are, and deliveries under operator:read.
  const reads = useGrant("graph:read");
  if (error) return <Failure message={error} />;
  if (!status) return <Loading what="the service's status" />;
  const projector = status.projector;
  return (
    <>
      <dl className="facts">
        <Field label="Version">{status.version}</Field>
        <Field label="Observed">{status.observedAt}</Field>
        <Field label="Projection">{status.projectionLag} entries behind: ledger at {status.ledgerCheckpoint}, projected to {status.projectedCheckpoint}</Field>
        <Field label="Projector">{projector ? `${projector.state}, ${projector.consecutiveFailures} failures in a row` : "not reported"}</Field>
        {projector?.lastError && <Field label="Last error">{projector.lastError}</Field>}
        <Field label="Ingest">{status.ingest.accepted} accepted, {status.ingest.rejected} rejected</Field>
      </dl>
      <h2>Monitors</h2>
      {status.monitoring.length ? (
        <table>
          <thead>
            <tr>
              <th scope="col">Scope</th>
              <th scope="col">Source</th>
              <th scope="col">Endpoint</th>
              <th scope="col">Status</th>
              <th scope="col">Level</th>
              <th scope="col">Latest signal</th>
              <th scope="col">Invalidations</th>
            </tr>
          </thead>
          <tbody>
            {status.monitoring.map((item) => (
              <tr key={item.scopeId} data-scope={item.scopeId}>
                <td>{item.scopeId}</td>
                <td>{item.sourceId}</td>
                <td>{item.endpointId}</td>
                <td>{item.status}</td>
                <td>{item.level}</td>
                <td>{item.latestSignal ?? "none"}</td>
                <td>{Object.entries(item.invalidations).map(([code, count]) => `${count} ${words(code)}`).join(", ") || "none"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <p>No monitoring scope is registered.</p>}
      {reads ? <Schedules /> : (
        <section aria-labelledby="schedules-heading">
          <h2 id="schedules-heading">Schedules</h2>
          <p>Schedules are read under graph:read, which your grants don't include.</p>
        </section>
      )}
      <Deliveries />
    </>
  );
}

export function Diagnostics() {
  const [receipt, setReceipt] = useState(query("receipt") ?? "");
  const [shown, setShown] = useState(query("receipt"));
  const { data, error } = useApi<Record<string, unknown>>(shown ? `/api/v1/operator/diagnostics/${encodeURIComponent(shown)}` : null);
  return (
    <>
      <p>A rejected or quarantined submission keeps its raw payload until raw reduction. Look one up by its receipt.</p>
      <form className="inline-form" aria-label="Look up a diagnostic" onSubmit={(event) => { event.preventDefault(); setShown(receipt.trim()); }}>
        <label>Receipt ID <input value={receipt} onChange={(event) => setReceipt(event.target.value)} /></label>
        <button type="submit">Show</button>
      </form>
      {shown && (error ? <Failure message={error} /> : !data ? <Loading what="the diagnostic" /> : (
        <pre className="document" tabIndex={0} aria-label="Diagnostic and raw payload">{JSON.stringify(data, null, 2)}</pre>
      ))}
    </>
  );
}

export function IssueReport() {
  const navigate = useNavigate();
  const reads = useGrant("graph:read");
  const [reportEnd, setReportEnd] = useState("");
  const [environment, setEnvironment] = useState("");
  const [lookback, setLookback] = useState("");
  const [state, setState] = useState<string | null>(null);
  const issue = async () => {
    const body = JSON.stringify({ ...(reportEnd ? { reportEnd } : {}), ...(environment ? { environment } : {}),
      ...(lookback ? { lookbackSeconds: Number(lookback) } : {}) });
    for (let attempt = 0; attempt < 30; attempt += 1) {
      const result = await api<{ reportId?: string; status?: string; checkpoint: number }>("/api/v1/reports", { method: "POST", body });
      if (result.reportId && reads) {
        navigate(`/reports/${result.reportId}`);
        return;
      }
      if (result.reportId) {
        // Issuing and reading are separate grants, so an issuer may not be able to open what it issued.
        setState(`Issued report ${result.reportId} at checkpoint ${result.checkpoint}. Your grants don't include reading `
          + "reports, so a reader opens it.");
        return;
      }
      setState(`Waiting for projection, now at checkpoint ${result.checkpoint}…`);
      await new Promise((resolve) => window.setTimeout(resolve, 1000));
    }
    throw new Error("Projection didn't catch up within 30 seconds. Try again shortly.");
  };
  return (
    <>
      <p>Issuing keeps an immutable copy of the report and records each finding's history. Issuing again for the same
        request at the same checkpoint returns the same report.</p>
      <form className="inline-form" aria-label="Issue a report" onSubmit={(event) => {
        event.preventDefault();
        setState("Issuing…");
        issue().catch((reason: ApiError | Error) => setState(reason.message));
      }}>
        <label>Report end <input value={reportEnd} onChange={(event) => setReportEnd(event.target.value)} placeholder="now" /></label>
        <label>Environment <input value={environment} onChange={(event) => setEnvironment(event.target.value)} placeholder="production" /></label>
        <label>Lookback in seconds <input value={lookback} onChange={(event) => setLookback(event.target.value)}
          inputMode="numeric" pattern="[1-9][0-9]*" placeholder="604800" /></label>
        <button type="submit">Issue</button>
      </form>
      {state && <p role="status">{state}</p>}
    </>
  );
}

