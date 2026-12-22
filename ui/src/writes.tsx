import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, type Schemas } from "./api/client";
import { Receipt, words } from "./components";
import { Link } from "./routing";
import { zip } from "./zip";

/** A command for the check to build, with the CLI's ID. */
export type CheckItem = { kind: string; data: Record<string, unknown>; basis?: number | string };
type Outcome = Schemas["RegistryCheckOutcome"];
type Checked = Schemas["RegistryCheckResult"];
type Command = { version: 1; commandId: string; kind: string; data: Record<string, unknown> };
type ReceiptBody = Schemas["Receipt"];
export type Sent = { files: CommandFile[]; receipts: { command: Command; receipt: ReceiptBody }[] };
export type CommandFile = { name: string; text: string; command: Command };

// The CLI command that sends each kind's file, beside glineage registry send, which sends any kind.
const FILE_FORMS: Record<string, string> = {
  register_endpoint: "endpoint register", set_alias: "endpoint alias", register_mapping: "endpoint map",
  register_source: "source register", register_scope: "coverage register", close_scope: "coverage close",
  propose_agreement: "agreement propose", activate_agreement: "agreement activate", amend_agreement: "agreement amend",
  suspend_agreement: "agreement suspend", terminate_agreement: "agreement terminate",
  supersede_contract_version: "agreement supersede", set_dataset_classification: "classification set",
  set_classification_scale: "classification scale set",
};

/** The UTC time to the microsecond, as --save stamps its files. A browser's clock gives milliseconds. */
function stamp(at: Date) {
  return at.toISOString().replace(/[-:]/g, "").replace(/\.(\d{3})Z$/, "$1000Z");
}

/** Each command as a file, named and written as --save names and writes it, in the order it is sent. */
export function commandFiles(commands: Command[], at = new Date()): CommandFile[] {
  const prefix = stamp(at);
  return commands.map((command, index) => ({
    name: `${prefix}-${String(index + 1).padStart(2, "0")}-${command.commandId}.json`,
    text: `${JSON.stringify(command, null, 2)}\n`,
    command,
  }));
}

/** A blob URL for the parts, made and revoked by the effect, so a remount, as StrictMode makes, never keeps a revoked one. */
function useDownload(parts: BlobPart[] | null, type: string) {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!parts) {
      setUrl(null);
      return undefined;
    }
    const made = URL.createObjectURL(new Blob(parts, { type }));
    setUrl(made);
    return () => URL.revokeObjectURL(made);
  }, [parts, type]);
  return url;
}

function FileLink({ file }: { file: CommandFile }) {
  const parts = useMemo(() => [file.text], [file.text]);
  const url = useDownload(parts, "application/json");
  return url ? <a href={url} download={file.name}>{file.name}</a> : null;
}

/** The files of a write, one per command, a ZIP of them all when there are several, and the commands that send them. */
export function CommandFiles({ files }: { files: CommandFile[] }) {
  const archive = useMemo(() => (files.length > 1 ? [zip(files)] : null), [files]);
  const name = files.length ? `${files[0].name.split("-")[0]}-commands.zip` : "";
  const url = useDownload(archive as BlobPart[] | null, "application/zip");
  return (
    <section className="command-files" aria-label="Command files">
      <h3>Command files</h3>
      <p>Each file holds one command document, named as the CLI's <code>--save</code> names its files. CI can check
        them with <code>glineage registry send --check</code>, and send them with <code>glineage registry send</code>.</p>
      <ul>
        {files.map((file) => (
          <li key={file.name} data-command-file={file.name}>
            <FileLink file={file} />
            <br />
            <code>glineage registry send {file.name}</code>
            {FILE_FORMS[file.command.kind] && <> or <code>glineage {FILE_FORMS[file.command.kind]} {file.name}</code></>}
          </li>
        ))}
      </ul>
      {url && <p><a href={url} download={name}>All {files.length} files as {name}</a>, which
        <code> glineage registry send FOLDER</code> sends in order once unzipped.</p>}
    </section>
  );
}

function classified(item: Schemas["CheckClassification"]) {
  return item.label ? `${item.label}${item.source === "none" ? "" : ` from the ${item.source}`}` : "unclassified";
}

function Effect({ effect }: { effect: Schemas["RegistryCheckEffect"] }) {
  const facts: string[] = [];
  const classifies = effect.edges?.some((item) => item.classification);
  if (effect.revision) {
    facts.push(`Revision ${effect.revision.revisionId} would be ${effect.revision.status}`
      + (effect.revision.effectiveFrom ? ` from ${effect.revision.effectiveFrom}` : "") + ".");
  }
  for (const closure of effect.closes ?? []) {
    facts.push(`Revision ${closure.revisionId} would be ${closure.status} at ${closure.effectiveAt}.`);
  }
  if (effect.pinnedBy) {
    facts.push(effect.pinnedBy.length
      ? `Reports would show version lag for ${effect.pinnedBy.map((item) => `${item.agreementId} revision ${item.revisionId} (${item.status})`).join(", ")}.`
      : "No revision in force or awaiting activation pins this version.");
  }
  if (effect.override) {
    facts.push(`The override would change from ${effect.override.before ?? "none"} to ${effect.override.after ?? "none"}.`);
  }
  for (const endpoint of effect.endpoints ?? []) {
    facts.push(`${endpoint.endpointId} would be ${endpoint.change === "mapped" ? "mapped" : "relinked"} to ${endpoint.toEndpointId}.`);
  }
  if (effect.admits) {
    facts.push(effect.admitCount
      ? `It would admit ${effect.admitCount} refused jobs: ${effect.admits.map((job) => `${job.namespace} / ${job.name}`).join(", ")}.`
      : "It admits no job the source was refused for.");
  }
  return (
    <>
      {facts.map((fact) => <p key={fact}>{fact}</p>)}
      {effect.edges && (
        effect.edges.length ? (
          <table>
            <caption>
              {effect.edgeCount === effect.edges.length ? `${effect.edgeCount} edges` : `${effect.edges.length} of ${effect.edgeCount} edges`},
              with their current findings
            </caption>
            <thead><tr><th scope="col">Edge</th><th scope="col">Dataset</th><th scope="col">Current findings</th>
              <th scope="col">From report</th>{classifies && <th scope="col">Classification, now and after</th>}</tr></thead>
            <tbody>
              {effect.edges.map((item) => (
                <tr key={JSON.stringify(item.edge)}>
                  <td>{item.edge.providerId} → {item.edge.consumerId}</td>
                  <td>{item.edge.dataset.namespace} / {item.edge.dataset.name}</td>
                  <td>{item.report ? (item.findings?.map(words).join(", ") || "none") : "Not in an issued report"}</td>
                  <td>{item.report ? <Link to={`/reports/${item.report.reportId}`}>through {item.report.reportEnd}</Link> : "none"}</td>
                  {classifies && <td>{item.classification
                    ? `${classified(item.classification.before)} → ${classified(item.classification.after)}` : "—"}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p>No edge GLineage has observed would be affected.</p>
      )}
    </>
  );
}

function OutcomeView({ outcome, index }: { outcome: Outcome; index: number }) {
  const command = outcome.command as unknown as Command;
  const label = `${index + 1}. ${words(command.kind)}`;
  return (
    <li data-outcome={outcome.outcome} data-kind={command.kind}>
      <strong>{label}</strong>:{" "}
      {outcome.outcome === "accepted" && "would be accepted."}
      {outcome.outcome === "already_recorded" && <>was already sent, with receipt <Receipt id={outcome.receipt!.receiptId} />.</>}
      {outcome.outcome === "refused" && (
        <span role="alert">would be refused: {outcome.refusal!.message} ({outcome.refusal!.code})</span>
      )}
      {outcome.outcome === "not_checked" && "not checked, because the command before it would be refused."}
      {outcome.effect && <Effect effect={outcome.effect} />}
      <details>
        <summary>Command {command.commandId}</summary>
        <pre className="document" tabIndex={0} aria-label={`Command document ${index + 1}`}>{JSON.stringify(command, null, 2)}</pre>
      </details>
    </li>
  );
}

/** A write: its form, then Check, which shows each command, what it would change and any refusal, then Send, offered
 * only after a check that the form hasn't changed since. Send sends the documents the check returned, unchanged. */
export function Write({ title, items, reportId, onSent, level = 3, children }: {
  title: string;
  /** The commands the form gives, or why it can't give them yet. */
  items: CheckItem[] | string;
  reportId?: string;
  onSent: (sent: Sent) => void;
  /** The heading level of the title, below the section the form is in. */
  level?: 3 | 4;
  children?: React.ReactNode;
}) {
  const Heading = level === 4 ? "h4" : "h3";
  const current = typeof items === "string" ? null : JSON.stringify({ items, reportId });
  const [checked, setChecked] = useState<{ for: string; result: Checked; files: CommandFile[] } | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const fresh = checked && checked.for === current ? checked : null;
  const sendable = fresh?.result.outcomes.every((item) => item.outcome === "accepted" || item.outcome === "already_recorded");

  const check = async () => {
    if (typeof items === "string") {
      setStatus(items);
      return;
    }
    setBusy(true);
    setStatus("Checking…");
    try {
      const result = await api<Checked>("/api/v1/registry/checks", { method: "POST",
        body: JSON.stringify({ commands: items, ...(reportId ? { reportId } : {}) }) });
      setChecked({ for: current!, result, files: commandFiles(result.outcomes.map((item) => item.command as unknown as Command)) });
      setStatus(result.outcomes.some((item) => item.outcome === "refused") ? "The check found a refusal." : "Checked. Nothing was recorded.");
    } catch (reason) {
      setStatus((reason as ApiError).message);
    } finally {
      setBusy(false);
    }
  };

  const send = async () => {
    if (!fresh) return;
    setBusy(true);
    setStatus("Sending…");
    const receipts: Sent["receipts"] = [];
    try {
      for (const file of fresh.files) {
        // The document the check returned, unchanged, so it carries the CLI's ID and a second send repeats its receipt.
        const receipt = await api<ReceiptBody>("/api/v1/registry/commands", { method: "POST",
          body: JSON.stringify(file.command) });
        receipts.push({ command: file.command, receipt });
      }
      setChecked(null);
      setStatus(null);
      onSent({ files: fresh.files, receipts });
    } catch (reason) {
      const error = reason as ApiError;
      setStatus(`Refused after ${receipts.length} of ${fresh.files.length} commands: ${error.message} (${error.code}). `
        + "Check again to see the registry as it is now.");
    } finally {
      setBusy(false);
    }
  };

  return (
    // The form's own message says what is missing, in words the browser's validation can't give.
    <form className="write" aria-label={title} noValidate onSubmit={(event) => { event.preventDefault(); void check(); }}>
      <Heading>{title}</Heading>
      {children}
      <p className="actions">
        <button type="submit" disabled={busy}>Check</button>{" "}
        {fresh && sendable && <button type="button" disabled={busy} onClick={() => void send()}>Send</button>}
      </p>
      {status && <p role="status">{status}</p>}
      {checked && !fresh && <p>The form changed after the check. Check again before sending.</p>}
      {fresh && (
        <>
          <ol className="outcomes" aria-label="Check">
            {fresh.result.outcomes.map((outcome, index) => <OutcomeView key={index} outcome={outcome} index={index} />)}
          </ol>
          <CommandFiles files={fresh.files} />
        </>
      )}
    </form>
  );
}

/** What a write sent: each receipt, and the files that send the same commands again. */
export function SentPanel({ sent, pending }: { sent: Sent; pending?: boolean }) {
  const last = sent.receipts[sent.receipts.length - 1]?.receipt;
  const heading = useRef<HTMLHeadingElement>(null);
  // The form that sent it may go, as an activated revision's does, so focus moves to what was sent.
  useEffect(() => heading.current?.focus(), [sent]);
  return (
    <section className="sent" aria-labelledby="sent-heading">
      <h2 id="sent-heading" ref={heading} tabIndex={-1}>Sent</h2>
      <ul>
        {sent.receipts.map(({ command, receipt }) => (
          <li key={command.commandId}>
            {words(command.kind)}: receipt <Receipt id={receipt.receiptId} /> at checkpoint {receipt.checkpoint}
          </li>
        ))}
      </ul>
      {pending && last && <p aria-live="polite">Waiting for projection to reach checkpoint {last.checkpoint}…</p>}
      <CommandFiles files={sent.files} />
    </section>
  );
}

/** The checkpoint a read must reach to show what was sent. */
export function sentCheckpoint(sent: Sent) {
  return Math.max(...sent.receipts.map((item) => item.receipt.checkpoint));
}
