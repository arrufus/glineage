import { useContext, useState } from "react";
import type { Returned, Schemas } from "../api/client";
import { Failure, Field, Loading, useApi, words } from "../components";
import { Link, SessionContext } from "../routing";
import { type CheckItem, type Sent, SentPanel, sentCheckpoint, Write } from "../writes";

type Agreement = Returned<"/api/v1/agreements/{agreementId}">;
type Revision = Schemas["AgreementRevision"];
// The terms a proposal carries. A revision read adds its provenance and status, which a new proposal leaves out.
const TERMS = ["agreementId", "revisionId", "providerId", "consumerId", "purpose", "selectors", "validFrom", "validTo",
  "cadenceSeconds", "cadenceTolerance", "volumeLimits", "permittedAttributes", "contractRefs"];

// Terms as a person reads them. The rest read as their names split into words.
const TERM_LABELS: Record<string, string> = { selectors: "datasets", cadenceSeconds: "cadence", contractRefs: "contracts" };
export function termLabel(term: string) {
  return TERM_LABELS[term] ?? term.replace(/[A-Z]/g, (letter) => ` ${letter.toLowerCase()}`);
}

/** An agreement's address, read at a checkpoint the page must reach. */
function agreementPath(agreementId: string, checkpoint: number) {
  return `/agreements/${encodeURIComponent(agreementId)}?minCheckpoint=${checkpoint}`;
}

function useParties() {
  const session = useContext(SessionContext);
  return { writes: session?.permissions.includes("agreement:write") ?? false, parties: session?.partyIds ?? [] };
}

/** Who can act, in words, for an action the session can't take. */
function only(parties: (string | null | undefined)[], role: string) {
  const named = parties.filter((party): party is string => Boolean(party));
  return named.length ? `${named.join(" or ")}, ${role}` : `${role}, which no registered endpoint names yet`;
}

function latestActivated(agreement: Agreement) {
  return agreement.revisions.filter((item) => item.activation)
    .sort((a, b) => b.activation!.checkpoint - a.activation!.checkpoint)[0];
}

/** The revision a new proposal starts from: the one active now, or else the one proposed last. */
function deciding(agreement: Agreement) {
  return agreement.revisions.find((item) => item.status === "active")
    ?? [...agreement.revisions].sort((a, b) => b.proposal!.checkpoint - a.proposal!.checkpoint)[0];
}

function TimeField({ label, value, onChange, hint }: { label: string; value: string; onChange: (value: string) => void;
  hint: string }) {
  return (
    <label>{label} <input value={value} onChange={(event) => onChange(event.target.value)} placeholder={hint} /></label>
  );
}

/** Propose a revision, filled in from the deciding revision. Either endpoint's party may propose. */
export function ProposeRevision({ agreement, onSent }: { agreement: Agreement; onSent: (sent: Sent) => void }) {
  const { writes, parties } = useParties();
  const base = deciding(agreement) as Revision & Record<string, unknown>;
  const [revisionId, setRevisionId] = useState("");
  const [purpose, setPurpose] = useState(String(base.purpose ?? ""));
  const [validFrom, setValidFrom] = useState(String(base.validFrom ?? ""));
  const [validTo, setValidTo] = useState(String(base.validTo ?? ""));
  if (!writes) return null;
  if (![agreement.providerPartyId, agreement.consumerPartyId].some((party) => party && parties.includes(party))) {
    return (
      <section aria-labelledby="propose-heading">
        <h2 id="propose-heading">A new revision</h2>
        <p className="who-acts">Only {only([agreement.providerPartyId, agreement.consumerPartyId], "the endpoints' parties")}, can propose a revision.</p>
      </section>
    );
  }
  const taken = agreement.revisions.some((item) => item.revisionId === revisionId.trim());
  // The form gives the validity, so the base revision's is left out of the terms it copies.
  const terms = Object.fromEntries(TERMS.filter((key) => key in base && key !== "validTo").map((key) => [key, base[key]]));
  const items: CheckItem[] | string = !revisionId.trim() ? "Give the new revision an ID."
    : taken ? `The agreement already has a revision ${revisionId.trim()}.`
      : !purpose.trim() ? "Say why the consumer receives the data."
        : [{ kind: "propose_agreement", data: {
          ...terms, agreementId: agreement.agreementId, revisionId: revisionId.trim(), purpose: purpose.trim(),
          validFrom: validFrom.trim(), ...(validTo.trim() ? { validTo: validTo.trim() } : {}),
        } }];
  return (
    <section aria-labelledby="propose-heading">
      <h2 id="propose-heading">A new revision</h2>
      <Write title="Propose a revision" items={items} onSent={onSent}>
      <p>The revision starts from revision {base.revisionId}'s terms. The provider's party then activates it.</p>
      <label>Revision ID <input value={revisionId} onChange={(event) => setRevisionId(event.target.value)} required /></label>
      <label>Purpose <input value={purpose} onChange={(event) => setPurpose(event.target.value)} required /></label>
      <TimeField label="Valid from" value={validFrom} onChange={setValidFrom} hint="RFC 3339 time" />
      <TimeField label="Valid to" value={validTo} onChange={setValidTo} hint="open-ended" />
      </Write>
    </section>
  );
}

/** Activate or amend a proposed revision, or suspend or terminate an active one. Only the provider's party can. */
export function RevisionActions({ agreement, revision, onSent }: { agreement: Agreement; revision: Revision;
  onSent: (sent: Sent) => void }) {
  const { writes, parties } = useParties();
  const [effectiveAt, setEffectiveAt] = useState("");
  const [closure, setClosure] = useState<"suspend_agreement" | "terminate_agreement">("suspend_agreement");
  if (!writes) return null;
  const proposed = !revision.activation;
  const active = revision.status === "active";
  if (!proposed && !active) return null;
  const provider = agreement.providerPartyId;
  if (!provider || !parties.includes(provider)) {
    const action = proposed ? "activate" : "suspend or terminate";
    return <p className="who-acts">Only {only([provider], "the provider's party")}, can {action} this revision.</p>;
  }
  const timing = effectiveAt.trim() ? { effectiveAt: effectiveAt.trim() } : {};
  const identity = { agreementId: agreement.agreementId, revisionId: revision.revisionId };
  if (proposed) {
    const predecessor = latestActivated(agreement);
    const kind = predecessor ? "amend_agreement" : "activate_agreement";
    const data = { ...identity, ...timing, ...(predecessor ? { expectedPredecessorRevisionId: predecessor.revisionId } : {}) };
    return (
      <Write title={predecessor ? `Amend: replace revision ${predecessor.revisionId} with ${revision.revisionId}`
        : `Activate revision ${revision.revisionId}`} items={[{ kind, data }]} onSent={onSent}>
        <TimeField label="Effective time" value={effectiveAt} onChange={setEffectiveAt} hint="the time of receipt" />
      </Write>
    );
  }
  return (
    <Write title={`Suspend or terminate revision ${revision.revisionId}`} items={[{ kind: closure, data: { ...identity, ...timing } }]}
      onSent={onSent}>
      <fieldset>
        <legend>Action</legend>
        <label><input type="radio" name={`closure-${revision.revisionId}`} checked={closure === "suspend_agreement"}
          onChange={() => setClosure("suspend_agreement")} /> Suspend</label>
        <label><input type="radio" name={`closure-${revision.revisionId}`} checked={closure === "terminate_agreement"}
          onChange={() => setClosure("terminate_agreement")} /> Terminate</label>
      </fieldset>
      <TimeField label="Effective time" value={effectiveAt} onChange={setEffectiveAt} hint="the time of receipt" />
    </Write>
  );
}

/** How a proposal drafted from a report differs from the registry's own copy of the draft, term by term. */
export function DraftChanges({ revision }: { revision: Revision }) {
  const origin = revision.origin;
  if (origin?.kind !== "evidence" || !origin.reportId) return null;
  // The registry stores an empty list for a list term a proposal leaves out, so an empty list counts as left out.
  const given = (terms: Record<string, unknown>) => Object.fromEntries(Object.entries(terms)
    .filter(([, value]) => !(Array.isArray(value) && !value.length)));
  const drafted = given((origin.draft?.proposal ?? {}) as Record<string, unknown>);
  const sent = given(revision as Revision & Record<string, unknown>);
  // The identity and the purpose are the steward's, so only the drafted terms are compared.
  const changes = TERMS.filter((term) => !["agreementId", "revisionId", "purpose"].includes(term)
    && (term in drafted || term in sent) && JSON.stringify(drafted[term]) !== JSON.stringify(sent[term]))
    .map((term) => `${termLabel(term)} ${!(term in sent) ? "left out" : term in drafted ? "changed" : "added"}`);
  return (
    <Field label="Drafted from">
      <Link to={`/reports/${origin.reportId}`}>an issued report</Link>'s draft {origin.draftId}.{" "}
      {origin.draft ? (changes.length ? `Changed from the draft: ${changes.join(", ")}.` : "Sent as drafted.")
        : "The registry kept no draft for it."}
    </Field>
  );
}

type Draft = Schemas["AgreementDraft"];
type Row = { edge: Schemas["Edge"]; findings: string[] };
// The drafted terms a steward may leave out or change. The selectors and the start come from the edge itself.
const OPTIONAL = ["cadenceSeconds", "volumeLimits", "permittedAttributes", "contractRefs"] as const;

function sameEdge(a: Schemas["Edge"], b: Schemas["Edge"]) {
  return a.providerId === b.providerId && a.consumerId === b.consumerId && a.dataset.namespace === b.dataset.namespace
    && a.dataset.name === b.dataset.name;
}

/** Draft an agreement for an undeclared flow of an issued report, and propose it with the draft as its origin. */
export function DraftAgreement({ reportId, row }: { reportId: string; row: Row }) {
  const { writes, parties } = useParties();
  const [sent, setSent] = useState<Sent | null>(null);
  const shown = writes && row.findings.includes("undeclared_flow");
  const { data, error } = useApi<Schemas["AgreementDrafts"]>(shown ? "/api/v1/discovery/agreements" : null,
    { method: "POST", body: JSON.stringify({ reportId }) });
  if (!shown) return null;
  const draft = data?.drafts.find((item) => sameEdge(item.edge, row.edge));
  return (
    <section aria-labelledby="draft-heading">
      <h2 id="draft-heading">Draft an agreement</h2>
      {error ? <Failure message={error} /> : !data ? <Loading what="the draft" /> : !draft ? <p>This report has no draft for the edge.</p>
        : sent ? (
          <>
            <SentPanel sent={sent} />
            <p><Link to={agreementPath(String(sent.files[0].command.data.agreementId), sentCheckpoint(sent))}>Open the agreement</Link></p>
          </>
        ) : ![draft.providerPartyId, draft.consumerPartyId].some((party) => party && parties.includes(party)) ? (
          <p className="who-acts">Only {only([draft.providerPartyId, draft.consumerPartyId], "the endpoints' parties")}, can propose an agreement for this flow.</p>
        ) : <DraftForm draft={draft} reportId={reportId} onSent={setSent} />}
    </section>
  );
}

/** What a drafted term was drafted from. The permitted attributes name their column evidence, as the CLI does. */
function draftedFrom(term: Schemas["DraftTerm"]) {
  if (term.bases?.length) {
    return term.bases.map((basis) => basis === "columnLineage" ? "column lineage" : "input schemas").join(" and ");
  }
  return words(term.basis);
}

function termValue(value: unknown) {
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

function DraftForm({ draft, reportId, onSent }: { draft: Draft; reportId: string; onSent: (sent: Sent) => void }) {
  const proposal = draft.proposal as Record<string, unknown>;
  const [purpose, setPurpose] = useState("");
  const [agreementId, setAgreementId] = useState(String(proposal.agreementId));
  const [revisionId, setRevisionId] = useState(String(proposal.revisionId));
  const [included, setIncluded] = useState<Record<string, boolean>>(
    Object.fromEntries(OPTIONAL.map((term) => [term, term in proposal])));
  const [cadence, setCadence] = useState(proposal.cadenceSeconds === undefined ? "" : String(proposal.cadenceSeconds));
  const terms: Record<string, unknown> = Object.fromEntries(Object.entries(proposal).filter(([key]) =>
    !(OPTIONAL as readonly string[]).includes(key) || included[key]));
  if (included.cadenceSeconds && cadence.trim() !== String(proposal.cadenceSeconds ?? "")) terms.cadenceSeconds = Number(cadence);
  const changed = OPTIONAL.some((term) => (term in proposal) !== Boolean(included[term]))
    || (included.cadenceSeconds && terms.cadenceSeconds !== proposal.cadenceSeconds);
  const items: CheckItem[] | string = !purpose.trim() ? "Say why the consumer receives the data. A draft never says."
    : changed && revisionId.trim() === proposal.revisionId
      ? "The terms differ from the draft, whose revision ID names its terms. Give the revision another ID."
      : included.cadenceSeconds && !(Number.isInteger(terms.cadenceSeconds) && Number(terms.cadenceSeconds) > 0)
        ? "The cadence is a whole number of seconds."
        : [{ kind: "propose_agreement", data: { ...terms, agreementId: agreementId.trim(), revisionId: revisionId.trim(),
          purpose: purpose.trim(), origin: { kind: "evidence", reportId, draftId: draft.draftId } } }];
  return (
    <Write title="Propose the drafted agreement" items={items} reportId={reportId} onSent={onSent}>
      <p>The draft comes from {draft.observations} undeclared observations. The registry keeps its own copy of the draft
        beside what you send, so the agreement shows any term you changed.</p>
      <dl className="facts">
        {Object.entries(draft.terms).map(([term, basis]) => (
          <Field key={term} label={termLabel(term)}>
            {basis.status === "drafted" ? `drafted from the ${draftedFrom(basis)}` : `left out: ${words(basis.reasonCode)}`}
            {term in proposal && ` · ${termValue(proposal[term])}`}
            {basis.status === "drafted" && basis.lineageIncomplete && " · the lineage may not show every attribute"}
          </Field>
        ))}
      </dl>
      <label>Purpose <input value={purpose} onChange={(event) => setPurpose(event.target.value)} required /></label>
      <label>Agreement ID <input value={agreementId} onChange={(event) => setAgreementId(event.target.value)} required /></label>
      <label>Revision ID <input value={revisionId} onChange={(event) => setRevisionId(event.target.value)} required /></label>
      <fieldset>
        <legend>Drafted terms to keep</legend>
        {OPTIONAL.filter((term) => term in proposal).map((term) => (
          <label key={term}><input type="checkbox" checked={included[term]}
            onChange={(event) => setIncluded({ ...included, [term]: event.target.checked })} /> {termLabel(term)}</label>
        ))}
        {OPTIONAL.every((term) => !(term in proposal)) && <p>The draft has no optional term.</p>}
      </fieldset>
      {included.cadenceSeconds && (
        <label>Cadence in seconds <input value={cadence} inputMode="numeric" onChange={(event) => setCadence(event.target.value)} /></label>
      )}
    </Write>
  );
}

type Awaited = Schemas["AwaitingRevision"] & { endsAt?: string; reason?: string };

function AwaitingTable({ caption, items, checkpoint, detail }: { caption: string; items: Awaited[]; checkpoint: number;
  detail: (item: Awaited) => string }) {
  if (!items.length) return <p>{caption}: none.</p>;
  return (
    <table>
      <caption>{caption}</caption>
      <thead><tr><th scope="col">Agreement and revision</th><th scope="col">Provider and consumer</th>
        <th scope="col">Purpose</th><th scope="col">Detail</th></tr></thead>
      <tbody>
        {items.map((item) => (
          <tr key={`${item.agreementId} ${item.revisionId}`}>
            <td><Link to={agreementPath(item.agreementId, checkpoint)}>{item.agreementId}</Link> revision {item.revisionId}</td>
            <td>{item.providerId} → {item.consumerId}</td>
            <td>{item.purpose}</td>
            <td>{detail(item)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** What awaits the session's parties. The page reads registry state and keeps none of its own. */
export function Awaiting() {
  const { parties } = useParties();
  const path = parties.length ? `/api/v1/awaiting?${new URLSearchParams(parties.map((party) => ["partyId", party]))}` : null;
  const { data, error, pending } = useApi<Schemas["Awaiting"]>(path);
  if (!parties.length) return <p>Your sign-in acts for no party, so no agreement awaits it.</p>;
  if (error) return <Failure message={error} />;
  if (!data) return <Loading what="what awaits your parties" pending={pending} />;
  return (
    <>
      <p>For {data.partyIds.join(", ")}, at {data.at} (checkpoint {data.checkpoint}). Each revision links to its agreement,
        where its actions are.</p>
      <AwaitingTable caption="To activate" items={data.toActivate} checkpoint={data.checkpoint}
        detail={(item) => `Proposed ${item.proposedAt} by ${item.proposedBy} for ${item.proposalPartyIds.join(", ")}`} />
      <AwaitingTable caption="Awaiting the provider" items={data.awaitingProvider} checkpoint={data.checkpoint}
        detail={(item) => `Proposed ${item.proposedAt}. Awaits ${item.providerPartyId ?? "the provider's party"}`} />
      <AwaitingTable caption={`Lapsing within ${data.lapsingWithin} days`} items={data.lapsing} checkpoint={data.checkpoint}
        detail={(item) => `Ends ${item.endsAt}, ${item.reason}`} />
    </>
  );
}

/** Supersede one of a contract's versions. Only the provider's party can, and agreements that pin it then lag. */
export function SupersedeVersion({ view, onSent }: { view: Schemas["ContractAdoption"]; onSent: (sent: Sent) => void }) {
  const session = useContext(SessionContext);
  const superseded = new Set(view.supersededVersions.map((item) => item.version));
  const open = view.registeredVersions.filter((version) => !superseded.has(version));
  // Newest first, so the oldest version still in force is the usual one to supersede.
  const [version, setVersion] = useState(open[open.length - 1] ?? "");
  const [effectiveAt, setEffectiveAt] = useState("");
  if (!session?.permissions.includes("contract:write")) return null;
  const provider = view.contract.providerPartyId;
  let body: React.ReactNode;
  if (!provider || !session.partyIds.includes(provider)) {
    body = <p className="who-acts">Only {only([provider], "the provider's party")}, can supersede a version.</p>;
  } else if (!open.length) {
    body = <p>Every registered version is superseded.</p>;
  } else {
    const { providerId, type, id } = view.contract;
    const items: CheckItem[] = [{ kind: "supersede_contract_version", data: {
      providerId, type, id, version, ...(effectiveAt.trim() ? { effectiveAt: effectiveAt.trim() } : {}) } }];
    body = (
      <Write title="Supersede a version" items={items} onSent={onSent}>
        <p>Agreements that pin a superseded version show version lag in reports. Nothing else changes.</p>
        <label>Version <select value={version} onChange={(event) => setVersion(event.target.value)}>
          {open.map((item) => <option key={item}>{item}</option>)}
        </select></label>
        <TimeField label="Effective time" value={effectiveAt} onChange={setEffectiveAt} hint="the time of receipt" />
      </Write>
    );
  }
  return <section aria-labelledby="supersede-heading"><h2 id="supersede-heading">Supersession</h2>{body}</section>;
}

/** Override a dataset's classification with a label, or clear the override, with a reason. */
export function ClassificationOverride({ read, onSent }: { read: Schemas["ClassificationRead"]; onSent: (sent: Sent) => void }) {
  const session = useContext(SessionContext);
  const labels = read.scale?.labels ?? [];
  const overridden = Boolean(read.classification.override);
  const [clear, setClear] = useState(false);
  const [label, setLabel] = useState(read.classification.label ?? labels[0] ?? "");
  const [reason, setReason] = useState("");
  if (!session?.permissions.includes("classification:write")) return null;
  const items: CheckItem[] | string = !reason.trim() ? "Give the reason for the override, which the registry records."
    : !clear && !label.trim() ? "Choose the label to classify the dataset with."
      : [{ kind: "set_dataset_classification", data: { ...read.dataset, classification: clear ? null : label.trim(),
        reason: reason.trim() } }];
  return (
    <section aria-labelledby="override-heading">
      <h2 id="override-heading">Override</h2>
      <Write title="Override the classification" items={items} onSent={onSent}>
        <p>An override applies to the dataset under every provider, ahead of what contracts say.</p>
        {overridden && (
          <fieldset>
            <legend>Action</legend>
            <label><input type="radio" name="override-action" checked={!clear} onChange={() => setClear(false)} /> Set a label</label>
            <label><input type="radio" name="override-action" checked={clear} onChange={() => setClear(true)} /> Clear the override</label>
          </fieldset>
        )}
        {!clear && (labels.length ? (
          <label>Label <select value={label} onChange={(event) => setLabel(event.target.value)}>
            {labels.map((item) => <option key={item}>{item}</option>)}
          </select></label>
        ) : <label>Label <input value={label} onChange={(event) => setLabel(event.target.value)} /></label>)}
        <label>Reason <input value={reason} onChange={(event) => setReason(event.target.value)} /></label>
      </Write>
    </section>
  );
}
