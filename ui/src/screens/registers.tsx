import { useEffect, useState } from "react";
import { apiFile, ApiError, type Schemas } from "../api/client";
import { Failure, Field, Loading, ShowMore, usePages, useShownMark, words } from "../components";
import { Link, query, useGrant, useNavigate, withQuery } from "../routing";
import { attributePath, classificationLabel, classificationPath } from "./contracts";

type Dataset = { namespace: string; name: string };
type Row = Schemas["RegisterRow"];
type Inferred = Schemas["InferredEdge"];
type Register = Schemas["ConsumerRegister"];
type Pin = Schemas["RegisterContractPin"];
type Agreement = Schemas["RegisterAgreement"];
type Movement = Schemas["RegisterMovement"];
type Transfer = Schemas["Transfer"];
type Impact = Schemas["Impact"];
type Consumer = Schemas["ImpactedConsumer"];

// Paths

export function datasetPath(dataset: Dataset, providerId?: string | null) {
  return withQuery("/datasets", { namespace: dataset.namespace, name: dataset.name, providerId });
}

export function endpointPath(endpointId: string) {
  return withQuery("/endpoints", { endpointId });
}

/** The impact of changing a dataset's attributes, or of moving a contract from one version to another. */
export function impactPath(change: { providerId: string; namespace?: string; name?: string; attribute?: string[];
  type?: string; id?: string; fromVersion?: string; toVersion?: string }) {
  const params = new URLSearchParams();
  for (const key of ["providerId", "namespace", "name", "type", "id", "fromVersion", "toVersion"] as const) {
    const value = change[key];
    if (value) params.set(key, value);
  }
  for (const name of change.attribute ?? []) params.append("attribute", name);
  return `/impact?${params}`;
}

/** The page's own at and since, passed on to what it reads and links to. */
function period() {
  return { at: query("at"), since: query("since") };
}

// Shared pieces

export function EndpointLink({ id }: { id: string }) {
  return <Link to={endpointPath(id)}>{id}</Link>;
}

export function DatasetLink({ dataset, providerId }: { dataset: Dataset; providerId?: string }) {
  return <Link to={datasetPath(dataset, providerId)}>{dataset.namespace} / {dataset.name}</Link>;
}

function agreementPath(agreement: Agreement) {
  return `/agreements/${encodeURIComponent(agreement.agreementId)}`;
}

function AgreementCell({ agreement, pending }: { agreement: Agreement | null; pending?: unknown[] }) {
  return (
    <>
      {agreement ? (
        <><Link to={agreementPath(agreement)}>{agreement.agreementId} {agreement.revisionId}</Link> {agreement.status}</>
      ) : "No agreement"}
      {pending?.length ? <>, {pending.length} {pending.length === 1 ? "proposal awaits" : "proposals await"} activation</> : null}
    </>
  );
}

export function pinText(pin: Pin) {
  const version = pin.version ?? `${pin.versionRange!.min} to ${pin.versionRange!.max}`;
  if (pin.status === "by_reference") return `${pin.type} ${pin.id} ${version}, cited by reference`;
  return `${pin.type} ${pin.id} ${version}, ${words(pin.status)}`;
}

function Pins({ pins }: { pins: Pin[] }) {
  if (!pins.length) return <>none</>;
  return (
    <>
      {pins.map((pin, index) => (
        <span key={index}>
          {index ? "; " : ""}{pinText(pin)}
          {pin.status === "by_reference" && pin.location && <> at <span className="location">{pin.location}</span></>}
        </span>
      ))}
    </>
  );
}

function moved(movement: Movement) {
  if (!movement.lastEventTime) return "No movement";
  const period = `${movement.observations} ${movement.observations === 1 ? "observation" : "observations"} in the period`;
  return `Last ${movement.lastEventTime}, ${period}`;
}

function attributesRead(row: Row) {
  const { read, observations } = row.attributes;
  const names = read.length ? read.map((item) => item.name).join(", ") : "none shown";
  if (!observations.total) return names;
  return `${names} (${observations.complete} of ${observations.total} with complete column evidence)`;
}

/** Export CSV and Export JSON, for people with the register:export grant. Each fetches the whole register with the
 * session's token, then offers the file to save, as command files are offered. */
export function ExportButtons({ path, what }: { path: string; what: string }) {
  const granted = useGrant("register:export");
  const [file, setFile] = useState<{ name: string; url: string } | null>(null);
  const [state, setState] = useState<{ busy?: boolean; error?: string }>({});
  useEffect(() => () => {
    if (file) URL.revokeObjectURL(file.url);
  }, [file]);
  if (!granted) return null;
  const make = (format: "csv" | "json") => {
    setState({ busy: true });
    apiFile(withQuery(path, { format }))
      .then(({ name, blob }) => {
        setFile({ name, url: URL.createObjectURL(blob) });
        setState({});
      })
      .catch((reason: ApiError) => setState({ error: reason.message }));
  };
  return (
    <div className="exports" role="group" aria-label={`Export ${what}`}>
      <button type="button" onClick={() => make("csv")} disabled={state.busy}>Export CSV</button>
      <button type="button" onClick={() => make("json")} disabled={state.busy}>Export JSON</button>
      <span aria-live="polite">
        {state.busy ? "Exporting…" : file ? <>Ready to save: <a href={file.url} download={file.name}>{file.name}</a></> : null}
      </span>
      {state.error && <p role="alert">The export couldn't be made: {state.error}</p>}
    </div>
  );
}

function PeriodForm({ path, label }: { path: string; label: string }) {
  const navigate = useNavigate();
  const [at, setAt] = useState(query("at") ?? "");
  const [since, setSince] = useState(query("since") ?? "");
  return (
    <form className="inline-form" aria-label={label} onSubmit={(event) => {
      event.preventDefault();
      navigate(withQuery(path, { at, since }));
    }}>
      <label>At <input value={at} onChange={(event) => setAt(event.target.value)} placeholder="now"
        aria-describedby="period-help" /></label>
      <label>Period from <input value={since} onChange={(event) => setSince(event.target.value)}
        placeholder="seven days before" aria-describedby="period-help" /></label>
      <button type="submit">Show</button>
      <span id="period-help" className="help">RFC 3339 times. Agreements, pins and coverage are as at that time, and
        measures come from the period up to it.</span>
    </form>
  );
}

// The consumer register's table

function RegisterTable({ caption, rows }: { caption: string; rows: Row[] }) {
  return (
    <table>
      <caption>{caption}</caption>
      <thead>
        <tr>
          <th scope="col">Edge</th>
          <th scope="col">Dataset</th>
          <th scope="col">Evidence</th>
          <th scope="col">Agreement</th>
          <th scope="col">Contract pins</th>
          <th scope="col">Movement</th>
          <th scope="col">Attributes read</th>
          <th scope="col">Classification</th>
          <th scope="col">Coverage</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={`${row.edge.providerId} ${row.edge.consumerId} ${row.edge.dataset.namespace} ${row.edge.dataset.name}`}
            data-consumer={row.edge.consumerId} data-provider={row.edge.providerId} data-evidence={row.evidence}>
            <td>
              <EndpointLink id={row.edge.providerId} /> → <EndpointLink id={row.edge.consumerId} />
              {row.transitEndpointIds?.length ? <><br />through {row.transitEndpointIds.join(", ")}</> : null}
            </td>
            <td><DatasetLink dataset={row.edge.dataset} providerId={row.edge.providerId} /></td>
            <td>{row.evidence}</td>
            <td><AgreementCell agreement={row.agreement} pending={row.pendingProposals} /></td>
            <td><Pins pins={row.contractPins} /></td>
            <td>{moved(row.movement)}</td>
            <td>{attributesRead(row)}</td>
            <td>{classificationLabel(row.classification)}</td>
            <td>{row.coverage.level}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function InferredTable({ items }: { items: Inferred[] | undefined }) {
  if (!items?.length) return null;
  return (
    <table>
      <caption>Inferred edges, which only a hand-off could have reached. They aren't consumers.</caption>
      <thead>
        <tr>
          <th scope="col">Edge</th>
          <th scope="col">Dataset</th>
          <th scope="col">Last observed</th>
          <th scope="col">Observations in the period</th>
          <th scope="col">Why inferred</th>
        </tr>
      </thead>
      <tbody>
        {items.map((item) => (
          <tr key={`${item.edge.providerId} ${item.edge.consumerId} ${item.edge.dataset.name}`} data-inferred={item.edge.consumerId}>
            <td>
              <EndpointLink id={item.edge.providerId} /> → <EndpointLink id={item.edge.consumerId} />
              {item.transitEndpointIds?.length ? <><br />through {item.transitEndpointIds.join(", ")}</> : null}
            </td>
            <td><DatasetLink dataset={item.edge.dataset} providerId={item.edge.providerId} /></td>
            <td>{item.lastEventTime}</td>
            <td>{item.observations}</td>
            <td>{item.reasons.map(words).join(", ") || "none given"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** One consumer register: its rows, page by page, its inferred edges and its exports. */
function ConsumerRegister({ subject, caption, what, empty, mark, onRead }: {
  subject: Record<string, string | null>; caption: string; what: string; empty: string; mark: string;
  onRead?: (register: Register) => React.ReactNode;
}) {
  const read = withQuery("/api/v1/consumers", { ...subject, ...period() });
  const pages = usePages<Row, Register>(read);
  useShownMark(mark, Boolean(pages.first));
  if (pages.error && !pages.items) return <Failure message={pages.error} />;
  if (!pages.items || !pages.first) return <Loading what="the register" />;
  return (
    <>
      {onRead?.(pages.first)}
      <p>{pages.first.count} {pages.first.count === 1 ? "edge" : "edges"} at {pages.first.at}, checkpoint{" "}
        {pages.first.checkpoint}, with measures from {pages.first.since}.</p>
      {pages.items.length ? <RegisterTable caption={caption} rows={pages.items} /> : <p>{empty}</p>}
      <ShowMore pages={pages} what="edges" />
      {pages.error && <Failure message={pages.error} />}
      <InferredTable items={pages.first.inferred} />
      <ExportButtons path={withQuery("/api/v1/exports/consumers", { ...subject, ...period() })} what={what} />
    </>
  );
}

// The dataset page

function DatasetForm() {
  const navigate = useNavigate();
  const [namespace, setNamespace] = useState(query("namespace") ?? "");
  const [name, setName] = useState(query("name") ?? "");
  const [providerId, setProviderId] = useState(query("providerId") ?? "");
  return (
    <form className="inline-form" aria-label="Open a dataset" onSubmit={(event) => {
      event.preventDefault();
      if (namespace && name) navigate(datasetPath({ namespace, name }, providerId));
    }}>
      <label>Namespace <input value={namespace} required onChange={(event) => setNamespace(event.target.value)} /></label>
      <label>Name <input value={name} required onChange={(event) => setName(event.target.value)} /></label>
      <label>Provider <input value={providerId} onChange={(event) => setProviderId(event.target.value)}
        placeholder="any" aria-describedby="dataset-help" /></label>
      <button type="submit">Open</button>
      <span id="dataset-help" className="help">The dataset's exact OpenLineage namespace and name. Leave the provider
        empty for every provider of the dataset. To open an endpoint instead, use the <Link to="/endpoints">endpoint
        form</Link>.</span>
    </form>
  );
}

function CheckChange({ dataset, providers }: { dataset: Dataset; providers: string[] }) {
  const navigate = useNavigate();
  const [providerId, setProviderId] = useState(providers[0] ?? "");
  const [names, setNames] = useState("");
  if (!providers.length) return null;
  return (
    <form className="inline-form" aria-labelledby="change-heading" onSubmit={(event) => {
      event.preventDefault();
      const attribute = names.split(",").map((item) => item.trim()).filter(Boolean);
      if (attribute.length) navigate(impactPath({ providerId, ...dataset, attribute }));
    }}>
      <h2 id="change-heading">Check a change</h2>
      {providers.length > 1 && (
        <label>Provider
          <select value={providerId} onChange={(event) => setProviderId(event.target.value)}>
            {providers.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>
      )}
      <label>Attributes to change <input value={names} required onChange={(event) => setNames(event.target.value)}
        aria-describedby="change-help" /></label>
      <button type="submit">Check</button>
      <span id="change-help" className="help">Names as column lineage writes them, separated by commas, such as
        email, address.city. The check lists who reads them.</span>
    </form>
  );
}

function DatasetFacts({ register }: { register: Register }) {
  const subject = register.subject;
  const dataset = subject.dataset!;
  const providers = subject.providers ?? [];
  const contracts = providers.flatMap((item) => (item.classification.contracts ?? []).map((contract) => ({
    providerId: item.providerId, ...contract })));
  return (
    <>
      <dl className="facts">
        <Field label="Dataset">{dataset.namespace} / {dataset.name}</Field>
        {subject.providerId && <Field label="Provider">only <EndpointLink id={subject.providerId} /></Field>}
        {providers.map((item) => (
          <Field key={item.providerId} label={`From ${item.providerId}`}>
            <EndpointLink id={item.providerId} />, classified{" "}
            <Link to={classificationPath(item.providerId, dataset)}>{classificationLabel(item.classification)}</Link>
          </Field>
        ))}
        <Field label="Described by">
          {contracts.length ? contracts.map((item, index) => (
            <span key={`${item.providerId} ${item.receiptId} ${item.dataset}`}>
              {index ? "; " : ""}
              <Link to={withQuery("/contracts/adoption", { providerId: item.providerId, type: item.type, id: item.id })}>
                {item.type} {item.id} {item.version}</Link>, dataset {item.dataset} ({item.join})
              {item.properties?.length ? `, classified on ${item.properties.map(attributePath).join(", ")}` : ""}
            </span>
          )) : "no registered contract"}
        </Field>
      </dl>
      <CheckChange dataset={dataset} providers={providers.map((item) => item.providerId)} />
    </>
  );
}

export function Datasets() {
  const [namespace, name, providerId] = [query("namespace"), query("name"), query("providerId")];
  if (!namespace || !name) {
    return (
      <>
        <p>Open a dataset to see who reads it, under what terms, and what evidence shows it.</p>
        <DatasetForm />
      </>
    );
  }
  const subject = { namespace, name, providerId };
  return (
    <>
      <DatasetForm key={window.location.search} />
      <PeriodForm path={datasetPath({ namespace, name }, providerId)} label="Choose the time and period" />
      <ConsumerRegister key={window.location.search} subject={subject} what="this dataset's consumers"
        mark="glineage:dataset-shown"
        caption={`Who reads ${namespace} / ${name}, by edge`} empty="Nobody reads this dataset, and no agreement names it."
        onRead={(register) => <DatasetFacts register={register} />} />
    </>
  );
}

// The endpoint page

function EndpointForm() {
  const navigate = useNavigate();
  const [endpointId, setEndpointId] = useState(query("endpointId") ?? "");
  return (
    <form className="inline-form" aria-label="Open an endpoint" onSubmit={(event) => {
      event.preventDefault();
      if (endpointId) navigate(endpointPath(endpointId));
    }}>
      <label>Endpoint ID <input value={endpointId} required onChange={(event) => setEndpointId(event.target.value)} /></label>
      <button type="submit">Open</button>
    </form>
  );
}

function EndpointFacts({ register }: { register: Register }) {
  const record = register.subject.endpoint!;
  return (
    <dl className="facts">
      <Field label="Endpoint">{record.endpointId}</Field>
      <Field label="Type">{record.endpointType ? words(record.endpointType) : "not registered"}</Field>
      <Field label="Environment">{record.environment ?? "none"}</Field>
      <Field label="Party">{record.partyId ?? "none"}</Field>
      {record.transit && <Field label="Transit">Hands data on to others</Field>}
      {record.direction && <Field label="Crosses the boundary">{record.direction}</Field>}
      {record.counterparty && <Field label="Counterparty">{record.counterparty.name} ({record.counterparty.type})</Field>}
    </dl>
  );
}

export function Endpoints() {
  const endpointId = query("endpointId");
  if (!endpointId) return <EndpointForm />;
  return (
    <>
      <PeriodForm path={endpointPath(endpointId)} label="Choose the time and period" />
      <section aria-labelledby="provides-heading">
        <h2 id="provides-heading">Provides</h2>
        <ConsumerRegister key={`provider ${window.location.search}`} subject={{ endpointId, role: "provider" }}
          what="what this endpoint provides" caption={`What ${endpointId} provides, by edge`} mark="glineage:provides-shown"
          empty="This endpoint provides nothing, and no agreement names it as a provider."
          onRead={(register) => <EndpointFacts register={register} />} />
      </section>
      <section aria-labelledby="consumes-heading">
        <h2 id="consumes-heading">Consumes</h2>
        <ConsumerRegister key={`consumer ${window.location.search}`} subject={{ endpointId, role: "consumer" }}
          what="what this endpoint consumes" caption={`What ${endpointId} consumes, by edge`} mark="glineage:consumes-shown"
          empty="This endpoint consumes nothing, and no agreement names it as a consumer." />
      </section>
    </>
  );
}

// The impact view

function names(paths: string[][] | undefined) {
  return (paths ?? []).map(attributePath).join(", ");
}

function ChangeFacts({ impact }: { impact: Impact }) {
  const change = impact.change;
  return (
    <>
      <dl className="facts">
        <Field label="Provider"><EndpointLink id={change.providerId} /></Field>
        {change.kind === "attributes" ? (
          <>
            <Field label="Dataset"><DatasetLink dataset={change.dataset!} providerId={change.providerId} /></Field>
            <Field label="Attributes changed">{change.attributes!.join(", ")}</Field>
          </>
        ) : (
          <Field label="Contract">
            <Link to={withQuery("/contracts/adoption", { providerId: change.providerId, type: change.type, id: change.id })}>
              {change.type} {change.id}</Link> from {change.fromVersion} to {change.toVersion}
          </Field>
        )}
        <Field label="At">{impact.at}, checkpoint {impact.checkpoint}, with reads from {impact.since}</Field>
        <Field label="Consumers">
          <span data-testid="impact-counts">{impact.counts.affected} affected, {impact.counts.unknown} unknown,{" "}
            {impact.counts.unaffected} unaffected, and {impact.counts.inferred} inferred</span>
        </Field>
      </dl>
      {change.datasets?.length ? (
        <table>
          <caption>What changes in each contract dataset from {change.fromVersion} to {change.toVersion}</caption>
          <thead>
            <tr>
              <th scope="col">Contract dataset</th>
              <th scope="col">Datasets</th>
              <th scope="col">Breaking</th>
              <th scope="col">Also changes</th>
            </tr>
          </thead>
          <tbody>
            {change.datasets.map((item) => {
              const breaking = [
                item.droppedInToVersion ? "the dataset is dropped" : "",
                item.breaking.dropped?.length ? `drops ${names(item.breaking.dropped)}` : "",
                item.breaking.retyped?.length ? `retypes ${item.breaking.retyped.map((entry) =>
                  `${attributePath(entry.path)} from ${entry.from} to ${entry.to}`).join(", ")}` : "",
              ].filter(Boolean);
              const listed = [
                item.addedInToVersion ? "the dataset is added" : "",
                item.listed.added?.length ? `adds ${names(item.listed.added)}` : "",
                item.listed.newlyRequired?.length ? `requires ${names(item.listed.newlyRequired)}` : "",
                item.listed.classificationChanged?.length ? `reclassifies ${item.listed.classificationChanged.map((entry) =>
                  `${attributePath(entry.path)} from ${entry.from ?? "none"} to ${entry.to ?? "none"}`).join(", ")}` : "",
                item.listed.typeUnchecked?.length ? `can't compare the types of ${names(item.listed.typeUnchecked)}` : "",
              ].filter(Boolean);
              return (
                <tr key={item.contractDataset} data-contract-dataset={item.contractDataset}>
                  <td>{item.contractDataset}</td>
                  <td>{item.datasets.map((dataset, index) => (
                    <span key={`${dataset.namespace} ${dataset.name}`}>{index ? ", " : ""}
                      <DatasetLink dataset={dataset} providerId={change.providerId} /></span>
                  ))}{item.datasets.length ? null : "none"}</td>
                  <td>{breaking.join("; ") || "nothing"}</td>
                  <td>{listed.join("; ") || "nothing"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : null}
    </>
  );
}

function why(consumer: Consumer) {
  if (consumer.status === "affected") {
    return (consumer.affectedAttributes ?? []).map((item) =>
      `reads ${item.reads.join(", ")} (${words(item.permission)}), last at ${item.lastRead}`).join("; ");
  }
  if (consumer.status === "unknown") {
    const unmatched = consumer.unmatchedNames?.length ? `: ${consumer.unmatchedNames.join(", ")}` : "";
    const permitted = consumer.permissions?.length
      ? `; ${consumer.permissions.map((item) => `${item.attribute} ${words(item.permission)}`).join(", ")}` : "";
    return `${words(consumer.reasonCode)}${unmatched}${permitted}`;
  }
  return consumer.readNames.length ? `reads only ${consumer.readNames.join(", ")}` : "reads none of it";
}

function AttributeForm({ change }: { change: { providerId: string; namespace: string; name: string } }) {
  const navigate = useNavigate();
  const [value, setValue] = useState("");
  return (
    <form className="inline-form" aria-label="Choose the attributes to change" onSubmit={(event) => {
      event.preventDefault();
      const attribute = value.split(",").map((item) => item.trim()).filter(Boolean);
      if (attribute.length) navigate(impactPath({ ...change, attribute }));
    }}>
      <label>Attributes to change <input value={value} required onChange={(event) => setValue(event.target.value)}
        aria-describedby="attribute-help" /></label>
      <button type="submit">Check</button>
      <span id="attribute-help" className="help">Names as column lineage writes them, separated by commas.</span>
    </form>
  );
}

export function ImpactView() {
  const params = new URLSearchParams(window.location.search);
  const [providerId, namespace, name] = [params.get("providerId"), params.get("namespace"), params.get("name")];
  const attributes = params.getAll("attribute");
  const contract = params.get("type") && params.get("id") && params.get("fromVersion") && params.get("toVersion");
  if (providerId && namespace && name && !attributes.length && !contract) {
    return (
      <>
        <p>Which attributes of <DatasetLink dataset={{ namespace, name }} providerId={providerId} /> from {providerId} would
          change?</p>
        <AttributeForm change={{ providerId, namespace, name }} />
      </>
    );
  }
  if (!providerId || !(attributes.length || contract)) {
    return <p>Check a change from a <Link to="/datasets">dataset's page</Link>, or a contract's adoption view.</p>;
  }
  return <Impacted key={window.location.search} search={window.location.search} />;
}

function Impacted({ search }: { search: string }) {
  const pages = usePages<Consumer, Impact>(`/api/v1/impact${search}`, (page) => page.consumers);
  useShownMark("glineage:impact-shown", Boolean(pages.first));
  if (pages.error && !pages.items) return <Failure message={pages.error} />;
  if (!pages.items || !pages.first) return <Loading what="the impact" />;
  const impact = pages.first;
  const contract = impact.change.kind === "contract";
  return (
    <>
      <ChangeFacts impact={impact} />
      {pages.items.length ? (
        <table>
          <caption>Each consumer, affected first, then unknown, then unaffected</caption>
          <thead>
            <tr>
              <th scope="col">Consumer</th>
              <th scope="col">Dataset</th>
              <th scope="col">Status</th>
              <th scope="col">Why</th>
              <th scope="col">Agreement</th>
              {contract && <th scope="col">Pins admit {impact.change.toVersion}</th>}
              <th scope="col">Evidence</th>
            </tr>
          </thead>
          <tbody>
            {pages.items.map((item) => (
              <tr key={`${item.edge.consumerId} ${item.edge.dataset.namespace} ${item.edge.dataset.name}`}
                data-consumer={item.edge.consumerId} data-status={item.status}>
                <td><EndpointLink id={item.edge.consumerId} /></td>
                <td><DatasetLink dataset={item.edge.dataset} providerId={item.edge.providerId} /></td>
                <td className={item.status === "affected" ? "flag" : undefined}>{item.status}</td>
                <td>{why(item)}</td>
                <td><AgreementCell agreement={item.agreement} /></td>
                {contract && <td>{item.pin ? words(item.pin.admits) : "—"}</td>}
                <td>{item.evidence}, {item.observations.total} observations in the period</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <p>No consumer reads what changes.</p>}
      <ShowMore pages={pages} what="consumers" />
      {pages.error && <Failure message={pages.error} />}
      {impact.inferred?.length ? (
        <InferredTable items={impact.inferred} />
      ) : null}
    </>
  );
}

// The external transfer register

function FindingCell({ finding }: { finding: Transfer["finding"] }) {
  if (!finding.report) return <>No issued report holds it</>;
  return (
    <>
      {words(finding.primary)} in <Link to={`/reports/${finding.report.reportId}`}>the report through{" "}
        {finding.report.reportEnd}</Link>
    </>
  );
}

export function Transfers() {
  const navigate = useNavigate();
  const direction = query("direction");
  const read = withQuery("/api/v1/transfers", { direction, ...period() });
  const pages = usePages<Transfer, Schemas["TransferRegister"]>(read);
  useShownMark("glineage:transfers-shown", Boolean(pages.first));
  return (
    <>
      <div className="filters">
        <label>Direction{" "}
          <select value={direction ?? ""} onChange={(event) => navigate(withQuery("/transfers", {
            direction: event.target.value, ...period() }))}>
            <option value="">Both directions</option>
            <option value="outbound">Outbound</option>
            <option value="inbound">Inbound</option>
          </select>
        </label>
      </div>
      <PeriodForm path={withQuery("/transfers", { direction })} label="Choose the time and period" />
      {pages.error && !pages.items ? <Failure message={pages.error} /> : !pages.items || !pages.first
        ? <Loading what="the transfer register" /> : (
          <>
            <p>{pages.first.count} {pages.first.count === 1 ? "transfer" : "transfers"} at {pages.first.at}, checkpoint{" "}
              {pages.first.checkpoint}, with movement from {pages.first.since}. Outbound first, then the most sensitive,
              then those without an active agreement, then the most recent.</p>
            {pages.items.length ? (
              <table>
                <caption>Data that crosses the enterprise's boundary, with the authority for each transfer</caption>
                <thead>
                  <tr>
                    <th scope="col">Direction</th>
                    <th scope="col">Counterparty</th>
                    <th scope="col">Boundary</th>
                    <th scope="col">Inside</th>
                    <th scope="col">Dataset</th>
                    <th scope="col">Classification</th>
                    <th scope="col">Authority</th>
                    <th scope="col">Last moved</th>
                    <th scope="col">Finding</th>
                  </tr>
                </thead>
                <tbody>
                  {pages.items.map((item) => (
                    <tr key={`${item.edge.providerId} ${item.edge.consumerId} ${item.edge.dataset.namespace} ${item.edge.dataset.name}`}
                      data-transfer={item.boundary.endpointId} data-direction={item.direction}>
                      <td>{item.direction}</td>
                      <td>{item.counterparty.name} ({item.counterparty.type})</td>
                      <td><EndpointLink id={item.boundary.endpointId} /></td>
                      <td>{item.internal ? <EndpointLink id={item.internal.endpointId} /> : "none"}</td>
                      <td><DatasetLink dataset={item.edge.dataset} providerId={item.edge.providerId} /></td>
                      <td>{classificationLabel(item.classification)}</td>
                      <td>
                        <AgreementCell agreement={item.authority.agreement} pending={item.authority.pendingProposals} />
                        {item.authority.agreement && `, ${item.authority.agreement.purpose}`}
                        {item.authority.contractReferences.length ? <><br />Cites <Pins pins={item.authority.contractReferences} /></> : null}
                      </td>
                      <td>{item.movement.lastEventTime ?? "never"}</td>
                      <td><FindingCell finding={item.finding} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : <p>No data crosses the boundary. Register boundary endpoints, with their direction and counterparty, to
              list transfers.</p>}
            <ShowMore pages={pages} what="transfers" />
            {pages.error && <Failure message={pages.error} />}
            <ExportButtons path={withQuery("/api/v1/exports/transfers", { direction, ...period() })} what="the transfer register" />
          </>
        )}
    </>
  );
}
