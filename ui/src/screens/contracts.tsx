import { useState } from "react";
import type { Schemas } from "../api/client";
import { Failure, Field, Loading, Receipt, Receipts, ShowMore, useApi, usePages, words } from "../components";
import { Link, query, useNavigate, withQuery } from "../routing";
import { type Sent, SentPanel, sentCheckpoint } from "../writes";
import { datasetPath, impactPath } from "./registers";
import { ClassificationOverride, SupersedeVersion } from "./stewardship";

type Row = Schemas["Report"]["rows"][number];
type Pin = Schemas["ContractPin"];

/** An attribute path as one name: address.city, or tags[] for an array's items, as the CLI writes it. */
export function attributePath(path: string[]) {
  return path.map((segment, index) => (segment === "[]" || index === 0 ? segment : `.${segment}`)).join("");
}

export function pins(items: Pin[]) {
  return items.map((pin) => pin.version ?? `${pin.versionRange!.min} to ${pin.versionRange!.max}`).join(", ");
}

function adoptionPath(providerId: string, type: string, id: string, extra: Record<string, string | null> = {}) {
  return withQuery("/contracts/adoption", { providerId, type, id, ...extra });
}

// Contracts

type ContractItem = Schemas["ContractIdentity"] & { parsed: Schemas["ParsedContract"] };

export function ContractList() {
  const pages = usePages<ContractItem>("/api/v1/contracts");
  if (pages.error) return <Failure message={pages.error} />;
  if (!pages.items) return <Loading what="contracts" />;
  if (!pages.items.length) return <p>No contract is registered.</p>;
  return (
    <>
      <table>
        <caption>Registered contract versions, by provider, type, ID and version, at checkpoint {pages.checkpoint}</caption>
        <thead>
          <tr>
            <th scope="col">Provider</th>
            <th scope="col">Contract</th>
            <th scope="col">Version</th>
            <th scope="col">Datasets</th>
            <th scope="col">Adapter</th>
            <th scope="col">Registered</th>
          </tr>
        </thead>
        <tbody>
          {pages.items.map((item) => (
            <tr key={`${item.providerId} ${item.type} ${item.id} ${item.version}`} data-contract={`${item.type} ${item.id} ${item.version}`}>
              <td>{item.providerId}</td>
              <td><Link to={adoptionPath(item.providerId, item.type, item.id)}>{item.type} {item.id}</Link></td>
              <td>{item.version}</td>
              <td>{item.parsed.datasets.map((dataset) => dataset.name).join(", ")}</td>
              <td>{item.parsed.adapter.name} {item.parsed.adapter.version}</td>
              <td>{item.receipt.receivedAt} · <Receipt id={item.receipt.receiptId} /></td>
            </tr>
          ))}
        </tbody>
      </table>
      <ShowMore pages={pages} what="contract versions" />
    </>
  );
}

// Adoption

export function AdoptionView() {
  const navigate = useNavigate();
  const [providerId, type, id] = [query("providerId"), query("type"), query("id")];
  const [at, setAt] = useState(query("at") ?? "");
  const [since, setSince] = useState(query("since") ?? "");
  const chosen = Boolean(providerId && type && id);
  const [sent, setSent] = useState<Sent | null>(null);
  const minimum = sent ? sentCheckpoint(sent) : null;
  const { data, error, pending } = useApi<Schemas["ContractAdoption"]>(chosen
    ? withQuery("/api/v1/contracts/adoption", { providerId, type, id, at: query("at"), since: query("since"),
      minCheckpoint: minimum === null ? null : String(minimum) })
    : null);
  if (!chosen) return <p>Choose a contract from the <Link to="/contracts">contracts list</Link>.</p>;
  return (
    <>
      <form className="inline-form" aria-label="Choose the time and period" onSubmit={(event) => {
        event.preventDefault();
        navigate(adoptionPath(providerId!, type!, id!, { at, since }));
      }}>
        <label>At <input value={at} onChange={(event) => setAt(event.target.value)} placeholder="now"
          aria-describedby="adoption-help" /></label>
        <label>Changes since <input value={since} onChange={(event) => setSince(event.target.value)}
          placeholder="seven days before" aria-describedby="adoption-help" /></label>
        <button type="submit">Show</button>
        <span id="adoption-help" className="help">RFC 3339 times. The consumers are those at the time, and the changes
          are those after the period's start.</span>
      </form>
      {sent && <SentPanel sent={sent} pending={!data || (minimum !== null && data.checkpoint < minimum)} />}
      {error ? <Failure message={error} /> : !data ? <Loading what="the adoption view" pending={pending} /> : (
        <>
          <Adoption view={data} />
          <SupersedeVersion key={data.checkpoint} view={data} onSent={setSent} />
        </>
      )}
    </>
  );
}

function Adoption({ view }: { view: Schemas["ContractAdoption"] }) {
  const contract = view.contract;
  return (
    <>
      <dl className="facts">
        <Field label="Contract">{contract.type} {contract.id} from {contract.providerId}</Field>
        <Field label="At">{view.at}, checkpoint {view.checkpoint}</Field>
        <Field label="Registered">{view.registeredVersions.join(", ") || "none"}</Field>
        {view.registeredVersions.length > 1 && (
          <Field label="Check a change">
            {/* Versions come newest first, so each earlier one is offered against the newest. */}
            {view.registeredVersions.slice(1).map((version, index) => (
              <span key={version}>
                {index ? ", " : ""}
                <Link to={impactPath({ providerId: contract.providerId, type: contract.type, id: contract.id,
                  fromVersion: version, toVersion: view.registeredVersions[0] })}>
                  {version} to {view.registeredVersions[0]}</Link>
              </span>
            ))}
          </Field>
        )}
        <Field label="Superseded">
          {view.supersededVersions.length ? view.supersededVersions.map((item, index) => (
            <span key={item.receiptId}>{index ? ", " : ""}{item.version} from {item.effectiveAt} · <Receipt id={item.receiptId} /></span>
          )) : "none"}
        </Field>
      </dl>
      <section aria-labelledby="consumers-heading">
        <h2 id="consumers-heading">Consumers at {view.at}</h2>
        {view.consumers.length ? (
          <table>
            <thead>
              <tr>
                <th scope="col">Consumer</th>
                <th scope="col">Agreement</th>
                <th scope="col">Pins</th>
                <th scope="col">Covers</th>
                <th scope="col">Status</th>
                <th scope="col">Version lag</th>
                <th scope="col">Movement in the period</th>
              </tr>
            </thead>
            <tbody>
              {view.consumers.map((item) => {
                const movement = item.movement;
                return (
                  <tr key={`${item.agreement.agreementId} ${item.agreement.revisionId} ${pins([item.pin])}`} data-consumer={item.consumerId}>
                    <td>{item.consumerId}</td>
                    <td><Link to={`/agreements/${encodeURIComponent(item.agreement.agreementId)}`}>
                      {item.agreement.agreementId} {item.agreement.revisionId}</Link></td>
                    <td>{pins([item.pin])}</td>
                    <td>{item.registeredVersions.join(", ") || "none"}</td>
                    <td>{item.status}</td>
                    <td>{item.versionLag ? "yes" : "no"}</td>
                    <td>
                      {movement.observations} observations
                      {movement.latestEventTime ? `, latest ${movement.latestEventTime}` : ""}
                      {movement.claimedVersions.length ? `, claimed ${movement.claimedVersions.join(", ")}` : ""}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : <p>No active agreement cites this contract.</p>}
      </section>
      <section aria-labelledby="changes-heading">
        <h2 id="changes-heading">Changes since {view.since}</h2>
        {view.changes.length ? (
          <ol className="history">
            {view.changes.map((item, index) => (
              <li key={index} data-change={item.change}>
                {item.at}: {change(item)}
                {item.receiptId && <> · <Receipt id={item.receiptId} /></>}
              </li>
            ))}
          </ol>
        ) : <p>No change in the period.</p>}
      </section>
    </>
  );
}

function change(item: Schemas["ContractAdoption"]["changes"][number]) {
  const agreement = item.agreement ? ` (${item.agreement.agreementId} ${item.agreement.revisionId})` : "";
  if (item.change === "superseded") return `${item.version} superseded`;
  if (item.change === "amended") return `${item.consumerId} moved from ${pins(item.previous!.pins)} to ${pins(item.pins!)}${agreement}`;
  return `${item.consumerId} ${item.change} pinning ${pins(item.pins ?? [])}${agreement}`;
}

// Classification

export function classificationPath(providerId: string, dataset: { namespace: string; name: string }) {
  return withQuery("/classification", { providerId, namespace: dataset.namespace, name: dataset.name });
}

/** A classification as one phrase: its label, or unclassified. */
export function classificationLabel(classification: Schemas["Classification"] | undefined) {
  return classification ? (classification.label ?? "unclassified") : "—";
}

function ClassificationFacts({ classification }: { classification: Schemas["Classification"] }) {
  const override = classification.override;
  return (
    <dl className="facts">
      <Field label="Classification">
        {classification.label ? `${classification.label}, rank ${classification.rank}` : "unclassified"}
        {classification.onList === false ? " (not on the classification list)" : ""}
      </Field>
      <Field label="Source">{classification.source === "none" ? "none" : `the ${classification.source}`}</Field>
      {override && (
        <Field label="Override">set by {override.subject} at {override.receivedAt}: {override.reason} · <Receipt id={override.receiptId} /></Field>
      )}
      {classification.contracts?.map((item) => (
        <Field key={`${item.receiptId} ${item.dataset}`} label={`Contract ${item.type} ${item.id} ${item.version}`}>
          {item.dataset} ({item.join}): {item.label ?? "no label"}
          {item.properties?.length ? ` on ${item.properties.map(attributePath).join(", ")}` : ""} · <Receipt id={item.receiptId} />
        </Field>
      ))}
    </dl>
  );
}

export function ClassificationView() {
  const [providerId, namespace, name] = [query("providerId"), query("namespace"), query("name")];
  const [sent, setSent] = useState<Sent | null>(null);
  const minimum = sent ? sentCheckpoint(sent) : null;
  const { data, error, pending } = useApi<Schemas["ClassificationRead"]>(providerId && namespace && name
    ? withQuery("/api/v1/classifications", { providerId, namespace, name,
      minCheckpoint: minimum === null ? null : String(minimum) }) : null);
  if (!providerId || !namespace || !name) return <p>Open a dataset's classification from an edge.</p>;
  const panel = sent && <SentPanel sent={sent} pending={!data || (minimum !== null && data.checkpoint < minimum)} />;
  if (error) return <>{panel}<Failure message={error} /></>;
  if (!data) return <>{panel}<Loading what="the classification" pending={pending} /></>;
  return (
    <>
      {panel}
      <p>{data.dataset.namespace} / {data.dataset.name} from {data.providerId}, at checkpoint {data.checkpoint}.{" "}
        <Link to={datasetPath(data.dataset, data.providerId)}>Who reads this dataset</Link></p>
      <ClassificationFacts classification={data.classification} />
      <section aria-labelledby="overrides-heading">
        <h2 id="overrides-heading">Overrides</h2>
        {data.overrides.length ? (
          <ol className="history">
            {data.overrides.map((item) => (
              <li key={item.receiptId} data-override={item.classification ?? "cleared"}>
                {item.receivedAt} by {item.subject}: {item.classification ?? "cleared"} · {item.reason} · <Receipt id={item.receiptId} />
              </li>
            ))}
          </ol>
        ) : <p>No override has been recorded for this dataset.</p>}
      </section>
      <section aria-labelledby="scale-heading">
        <h2 id="scale-heading">Classification list</h2>
        {data.scale ? (
          <p data-testid="classification-list">
            Lowest first: {data.scale.labels.join(", ")}. Set by {data.scale.subject} at {data.scale.receivedAt}: {data.scale.reason}
          </p>
        ) : <p>No classification list has been set, so every label ranks above an unclassified dataset alike.</p>}
      </section>
      <ClassificationOverride key={data.checkpoint} read={data} onSent={setSent} />
    </>
  );
}

// Sections of edge detail

export function ClassificationSection({ row }: { row: Row }) {
  const claims = row.classificationClaims ?? [];
  return (
    <section aria-labelledby="classification-heading">
      <h2 id="classification-heading">Classification</h2>
      {row.classification ? <ClassificationFacts classification={row.classification} /> : <p>Not classified in this report.</p>}
      <p><Link to={classificationPath(row.edge.providerId, row.edge.dataset)}>The dataset's classification and its overrides</Link></p>
      {claims.length > 0 && (
        <table>
          <caption>Classifications that events claimed. A claim never changes the classification.</caption>
          <thead>
            <tr>
              <th scope="col">Event time</th>
              <th scope="col">Claimed</th>
              <th scope="col">Source</th>
              <th scope="col">Check</th>
              <th scope="col">Receipt</th>
            </tr>
          </thead>
          <tbody>
            {claims.map((claim) => (
              <tr key={`${claim.receiptId} ${claim.label}`} data-claim={claim.status}>
                <td>{claim.eventTime}</td>
                <td>{claim.label}</td>
                <td>{claim.source ?? "not given"}</td>
                <td className={claim.status === "matches" ? undefined : "flag"}>{claimCheck(claim)}</td>
                <td><Receipt id={claim.receiptId} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export function claimCheck(claim: Schemas["ClassificationClaim"]) {
  if (claim.status === "matches") return `Matches ${claim.classification}`;
  if (claim.status === "differs") return `Differs: the dataset is classified ${claim.classification}`;
  return "Can't be checked: the dataset is unclassified";
}

function contractName(check: Schemas["SchemaCheck"]) {
  if (check.contract) return `${check.contract.type} ${check.contract.id} ${check.contract.version}`;
  const reference = check.contractRef;
  const range = reference.versionRange;
  return `${reference.type} ${reference.id} ${range ? `${range.min} to ${range.max}` : reference.version}`;
}

export function SchemaChecks({ row }: { row: Row }) {
  const checks = row.schemaChecks ?? [];
  if (!checks.length) return null;
  return (
    <section aria-labelledby="schema-heading">
      <h2 id="schema-heading">Schema checks</h2>
      {checks.map((check, index) => (
        <article key={index} className="check" data-schema-check={check.status} aria-labelledby={`schema-${index}`}>
          <h3 id={`schema-${index}`}>{words(check.status)} at {check.eventTime} against {contractName(check)}</h3>
          <dl className="facts">
            <Field label="Agreement">
              <Link to={`/agreements/${encodeURIComponent(check.agreement.agreementId)}`}>
                {check.agreement.agreementId} revision {check.agreement.revisionId}</Link>
            </Field>
            {check.contract && (
              <Field label="Contract compared">
                <Link to={adoptionPath(row.edge.providerId, check.contract.type, check.contract.id)}>
                  {check.contract.type} {check.contract.id} {check.contract.version}</Link>
                , dataset {check.contract.dataset} ({check.contract.join}), adapter {check.contract.adapter.name}{" "}
                {check.contract.adapter.version} · <Receipt id={check.contract.receiptId} />
              </Field>
            )}
            {check.reasonCode && <Field label="Why unknown">{words(check.reasonCode)}</Field>}
            {check.missing?.length ? <Field label="Missing">{check.missing.map(attributePath).join(", ")}</Field> : null}
            {check.retyped?.length ? (
              <Field label="Retyped">
                {check.retyped.map((item) => `${attributePath(item.path)} ${item.expected} → ${item.observed}`).join("; ")}
              </Field>
            ) : null}
            {check.added?.length ? <Field label="Added">{check.added.map(attributePath).join(", ")}</Field> : null}
            {check.presenceUnchecked?.length ? (
              <Field label="Presence not checked">
                {check.presenceUnchecked.map((item) => `${attributePath(item.path)} (${words(item.reason)})`).join(", ")}
              </Field>
            ) : null}
            {check.typeUnchecked?.length ? <Field label="Type not checked">{check.typeUnchecked.map(attributePath).join(", ")}</Field> : null}
            {check.caseHints?.length ? (
              <Field label="Differ only in case">
                {check.caseHints.map((item) => `${attributePath(item.contract)} and ${attributePath(item.observed)}`).join(", ")}
              </Field>
            ) : null}
            {check.schemaReceiptId && <Field label="Schema evidence"><Receipt id={check.schemaReceiptId} /></Field>}
          </dl>
        </article>
      ))}
    </section>
  );
}

export function AttributeChecks({ row }: { row: Row }) {
  const checks = row.attributeChecks ?? [];
  if (!checks.length) return null;
  const classified = new Map((row.attributeClassifications ?? []).map((item) => [item.name, item.classification]));
  return (
    <section aria-labelledby="attributes-heading">
      <h2 id="attributes-heading">Attribute checks</h2>
      {checks.map((check, index) => (
        <article key={index} className="check" data-attribute-check={check.status} aria-labelledby={`attributes-${index}`}>
          <h3 id={`attributes-${index}`}>
            {check.status === "out_of_scope" ? "Outside the permitted list" : words(check.status)} at {check.eventTime}
          </h3>
          <dl className="facts">
            <Field label="Agreement">
              <Link to={`/agreements/${encodeURIComponent(check.agreement.agreementId)}`}>
                {check.agreement.agreementId} revision {check.agreement.revisionId}</Link>
            </Field>
            {check.basis && <Field label="From">{check.basis === "columnLineage" ? "column lineage" : "the input schema"}</Field>}
            {check.reasonCode && <Field label="Why unknown">{words(check.reasonCode)}</Field>}
            {check.outOfScope?.length ? <Field label="Outside the list">{check.outOfScope.join(", ")}</Field> : null}
            {check.schemaReceiptId && <Field label="Schema evidence"><Receipt id={check.schemaReceiptId} /></Field>}
          </dl>
          {check.attributes?.length ? (
            <table>
              <caption>Attributes the observation shows moved</caption>
              <thead>
                <tr>
                  <th scope="col">Attribute</th>
                  <th scope="col">Permitted</th>
                  <th scope="col">Classification</th>
                  <th scope="col">Transformations</th>
                  <th scope="col">Evidence</th>
                </tr>
              </thead>
              <tbody>
                {check.attributes.map((attribute) => (
                  <tr key={attribute.name} data-attribute={attribute.name}>
                    <td>{attribute.name}</td>
                    <td>{check.outOfScope?.includes(attribute.name) ? "no" : check.status === "unknown" ? "unknown" : "yes"}</td>
                    <td>{classified.get(attribute.name) ?? "none given"}</td>
                    <td>{attribute.transformations?.join(", ") || "none given"}</td>
                    <td><Receipts ids={attribute.receipts} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : null}
        </article>
      ))}
    </section>
  );
}
