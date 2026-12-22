import { useState } from "react";
import type { Schemas } from "../api/client";
import { Failure, Field, Loading, useApi, words } from "../components";
import { query, useGrant, useNavigate, withQuery } from "../routing";
import { type CheckItem, type Sent, SentPanel, sentCheckpoint, Write } from "../writes";

type Group = Schemas["EndpointGroup"];
type Suggestion = Schemas["ScopeSuggestions"]["suggestions"][number];
// The CLI's endpoint types. A boundary endpoint is registered by hand, never from discovery.
const ENDPOINT_TYPES = ["application", "data_store", "api", "report", "model", "agent"];
const SHOWN_MEMBERS = 50;
// The most commands one check takes. A larger group is divided with split, or accepted through the CLI.
const MAX_COMMANDS = 50;

/** Discovery's suggestions, each accepted after a check. Accepting reads nothing old: the commands carry the
 * checkpoint the suggestions were read at, so the CLI's discover accept would give them the same IDs. */
export function Discovery() {
  const navigate = useNavigate();
  const reads = useGrant("graph:read");
  const diagnostics = useGrant("diagnostics:read");
  const [sent, setSent] = useState<Sent | null>(null);
  const [split, setSplit] = useState(query("split") ?? "");
  const minimum = sent ? String(sentCheckpoint(sent)) : null;
  const shown = { split: query("split"), sourceId: query("sourceId") };
  return (
    <>
      <p>Registrations GLineage suggests from the evidence it has received. Each is checked before it is sent.</p>
      <form className="inline-form" aria-label="Divide the suggestions" onSubmit={(event) => {
        event.preventDefault();
        navigate(withQuery("/discovery", { ...shown, split: split.trim() }));
      }}>
        <label>Split <input value={split} inputMode="numeric" onChange={(event) => setSplit(event.target.value)}
          aria-describedby="split-help" placeholder="0" /></label>
        <button type="submit">Show</button>
        <span id="split-help" className="help">Divide each namespace's names at the next segments after the prefix they
          share, from 0 to 8, as the CLI's --split does.</span>
      </form>
      {sent && <SentPanel sent={sent} />}
      <section aria-labelledby="groups-heading">
        <h2 id="groups-heading">Unregistered endpoints</h2>
        {reads ? <Groups split={shown.split} minimum={minimum} onSent={setSent} />
          : <p>Reading the groups needs graph:read, which your sign-in doesn't have.</p>}
      </section>
      <section aria-labelledby="scopes-heading">
        <h2 id="scopes-heading">Job scopes</h2>
        {diagnostics ? <Scopes shown={shown} minimum={minimum} onSent={setSent} />
          : <p>Reading the jobs a source was refused for needs diagnostics:read, which your sign-in doesn't have.</p>}
      </section>
    </>
  );
}

function Groups({ split, minimum, onSent }: { split: string | null; minimum: string | null; onSent: (sent: Sent) => void }) {
  const { data, error, pending } = useApi<Schemas["EndpointGroups"]>(
    withQuery("/api/v1/discovery/endpoints", { split, minCheckpoint: minimum }));
  if (error) return <Failure message={error} />;
  if (!data) return <Loading what="the endpoint groups" pending={pending} />;
  if (!data.groups.length) return <p>At checkpoint {data.checkpoint}, every endpoint GLineage has seen is registered or linked.</p>;
  return (
    <>
      <p>{data.groups.length} {data.groups.length === 1 ? "group" : "groups"} at checkpoint {data.checkpoint}.</p>
      {data.groups.map((group) => (
        <GroupView key={`${data.checkpoint} ${group.groupId}`} group={group} checkpoint={data.checkpoint} onSent={onSent} />
      ))}
    </>
  );
}

type Choice = { existing: boolean; endpointId: string; endpointType: string; party: string; environment: string };

/** A group's commands, as the CLI's discover accept builds them from its options. */
export function groupCommands(group: Group, choice: Choice, basis: number): CheckItem[] | string {
  if (group.status === "aliases_only") return group.commands.map((command) => ({ ...command, basis }));
  const target = choice.endpointId.trim();
  if (!target) return "Give the endpoint's ID.";
  const commands: CheckItem[] = [];
  if (!choice.existing) {
    if (!choice.party.trim()) return "Name the party that owns the endpoint. Discovery can't know it.";
    if (group.status === "flagged" && !choice.environment) return `Choose the endpoint's environment. ${group.reason?.message ?? ""}`;
    const endpoint: Record<string, unknown> = { ...group.commands[0].data, endpointId: target, partyId: choice.party.trim(),
      endpointType: choice.endpointType };
    if (group.status === "flagged") endpoint.environment = choice.environment;
    commands.push({ kind: "register_endpoint", data: endpoint, basis });
  }
  for (const command of group.commands.slice(1)) {
    commands.push({ kind: command.kind, basis,
      data: { ...command.data, [command.kind === "register_mapping" ? "endpointId" : "toEndpointId"]: target } });
  }
  return commands.length > MAX_COMMANDS
    ? `Accepting this group takes ${commands.length} commands, and a check takes ${MAX_COMMANDS}. Divide the groups with `
      + "Split, or accept the group with glineage discover accept."
    : commands;
}

function GroupView({ group, checkpoint, onSent }: { group: Group; checkpoint: number; onSent: (sent: Sent) => void }) {
  const suggested = group.commands[0]?.data as { endpointType?: string } | undefined;
  const [choice, setChoice] = useState<Choice>({
    existing: false, endpointId: group.endpoint.endpointId, endpointType: suggested?.endpointType ?? group.endpoint.endpointType ?? "",
    party: "", environment: "",
  });
  const set = (change: Partial<Choice>) => setChoice({ ...choice, ...change });
  const id = `group-${group.groupId}`;
  const members = group.members.slice(0, SHOWN_MEMBERS);
  return (
    <article className="group" aria-labelledby={id} data-group={group.groupId}>
      <h3 id={id}>{words(group.entityKind)} names in {group.namespace} matching {group.selector}</h3>
      <dl className="facts">
        <Field label="Status">{words(group.status)}{group.reason ? `: ${group.reason.message}` : ""}</Field>
        <Field label="Endpoint">{group.endpoint.endpointId}, {group.endpoint.registered ? "registered" : "suggested"}</Field>
        <Field label="Seen from">{group.environments.join(", ")}</Field>
      </dl>
      <table>
        <caption>{members.length === group.members.length ? `${group.members.length} members`
          : `The first ${members.length} of ${group.members.length} members`}</caption>
        <thead><tr><th scope="col">Name</th><th scope="col">Environment</th><th scope="col">Edges</th>
          <th scope="col">Observations</th><th scope="col">Last seen</th></tr></thead>
        <tbody>
          {members.map((member) => (
            <tr key={member.endpointId}>
              <td>{member.name}</td><td>{member.environment}</td><td>{member.edges}</td><td>{member.observations}</td>
              <td>{member.lastEventTime ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <Write title={`Accept group ${group.groupId}`} level={4} items={groupCommands(group, choice, checkpoint)} onSent={onSent}>
        {group.status === "aliases_only" ? (
          <p>Each member is linked to {group.endpoint.endpointId}, whose rule already names them.</p>
        ) : (
          <>
            <fieldset>
              <legend>Register</legend>
              <label><input type="radio" name={`${id}-target`} checked={!choice.existing} onChange={() => set({ existing: false })} />
                {" "}A new endpoint</label>
              <label><input type="radio" name={`${id}-target`} checked={choice.existing} onChange={() => set({ existing: true })} />
                {" "}Map to an endpoint that is already registered</label>
            </fieldset>
            <label>Endpoint ID <input value={choice.endpointId} onChange={(event) => set({ endpointId: event.target.value })} /></label>
            {!choice.existing && (
              <>
                <label>Endpoint type <select value={choice.endpointType} onChange={(event) => set({ endpointType: event.target.value })}>
                  {ENDPOINT_TYPES.map((type) => <option key={type} value={type}>{words(type)}</option>)}
                </select></label>
                <label>Party <input value={choice.party} onChange={(event) => set({ party: event.target.value })} /></label>
                {group.status === "flagged" && (
                  <label>Environment <select value={choice.environment} onChange={(event) => set({ environment: event.target.value })}>
                    <option value="">Choose one</option>
                    {group.environments.map((item) => <option key={item}>{item}</option>)}
                  </select></label>
                )}
              </>
            )}
          </>
        )}
      </Write>
    </article>
  );
}

function Scopes({ shown, minimum, onSent }: { shown: { split: string | null; sourceId: string | null };
  minimum: string | null; onSent: (sent: Sent) => void }) {
  const navigate = useNavigate();
  const [source, setSource] = useState(shown.sourceId ?? "");
  const { data, error, pending } = useApi<Schemas["ScopeSuggestions"]>(shown.sourceId
    ? withQuery("/api/v1/discovery/scopes", { sourceId: shown.sourceId, split: shown.split, minCheckpoint: minimum }) : null);
  let body: React.ReactNode;
  if (!shown.sourceId) body = <p>Name a source to see the jobs it was refused for, and the scopes that would admit them.</p>;
  else if (error) body = <Failure message={error} />;
  else if (!data) body = <Loading what="the scope suggestions" pending={pending} />;
  else if (!data.suggestions.length) body = <p>At checkpoint {data.checkpoint}, {data.sourceId}'s registration admits every job it was refused for.</p>;
  else body = data.suggestions.map((suggestion) => (
    <ScopeView key={`${data.checkpoint} ${suggestion.groupId}`} suggestion={suggestion} checkpoint={data.checkpoint} onSent={onSent} />
  ));
  return (
    <>
      <form className="inline-form" aria-label="Choose the source" onSubmit={(event) => {
        event.preventDefault();
        navigate(withQuery("/discovery", { ...shown, sourceId: source.trim() }));
      }}>
        <label>Source ID <input value={source} onChange={(event) => setSource(event.target.value)} /></label>
        <button type="submit">Show</button>
      </form>
      {body}
    </>
  );
}

function ScopeView({ suggestion, checkpoint, onSent }: { suggestion: Suggestion; checkpoint: number; onSent: (sent: Sent) => void }) {
  const id = `scope-${suggestion.groupId}`;
  return (
    <article className="group" aria-labelledby={id} data-scope={suggestion.groupId}>
      <h3 id={id}>Jobs in {suggestion.namespace} matching {suggestion.selector}</h3>
      <table>
        <caption>Refused jobs the scope would admit</caption>
        <thead><tr><th scope="col">Job</th><th scope="col">Runs refused</th><th scope="col">First refused</th>
          <th scope="col">Last refused</th></tr></thead>
        <tbody>
          {suggestion.jobs.map((job) => (
            <tr key={job.name}><td>{job.name}</td><td>{job.refused}</td><td>{job.firstRefusedAt}</td><td>{job.lastRefusedAt}</td></tr>
          ))}
        </tbody>
      </table>
      <Write title={`Accept scope ${suggestion.groupId}`} level={4} onSent={onSent}
        items={suggestion.commands.map((command) => ({ ...command, basis: checkpoint }))}>
        <p>The source is registered again, with this scope added. Runs already refused stay refused.</p>
      </Write>
    </article>
  );
}
