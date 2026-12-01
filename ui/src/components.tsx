import { useEffect, useState } from "react";
import { api, ApiError } from "./api/client";
import { Link } from "./routing";

/** Read one API document. Pending reads wait and try again while projection catches up. When the path changes, as a
 * filter does, the previous document stays until the next arrives, so the page and the keyboard focus stay put. */
export function useApi<T>(path: string | null, init?: RequestInit) {
  const [state, setState] = useState<{ data?: T; error?: string; pending?: number; refreshing?: boolean }>({});
  const body = init?.body;
  const method = init?.method;
  useEffect(() => {
    if (!path) return;
    let cancelled = false;
    let timer: number | undefined;
    const read = () => {
      api<T & { status?: string; checkpoint?: number; minCheckpoint?: number }>(path, { method, body })
        .then((data) => {
          if (cancelled) return;
          if (data && (data as { status?: string }).status === "pending") {
            setState((previous) => previous.data
              ? { ...previous, refreshing: true }
              : { pending: (data as { checkpoint?: number }).checkpoint });
            timer = window.setTimeout(read, 1000);
          } else {
            setState({ data });
          }
        })
        .catch((reason: ApiError) => !cancelled && setState({ error: reason.message }));
    };
    setState((previous) => (previous.data ? { data: previous.data, refreshing: true } : {}));
    read();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [path, method, body]);
  return state;
}

export function Loading({ what, pending }: { what: string; pending?: number }) {
  return (
    <p aria-live="polite">
      {pending === undefined ? `Reading ${what}…` : `Waiting for projection, now at checkpoint ${pending}…`}
    </p>
  );
}

export function Failure({ message }: { message: string }) {
  return <p role="alert">This couldn't be read: {message}</p>;
}

/** A finding code as words: undeclared_flow reads "undeclared flow". */
export function words(code: string | null | undefined) {
  return code ? code.replaceAll("_", " ") : "none";
}

export function Receipt({ id }: { id: string }) {
  return <Link to={`/evidence/${id}`}><code>{id.slice(0, 8)}</code></Link>;
}

export function Receipts({ ids }: { ids: string[] | undefined }) {
  if (!ids?.length) return <>none</>;
  return (
    <>
      {ids.map((id, index) => (
        <span key={id}>
          {index ? ", " : ""}
          <Receipt id={id} />
        </span>
      ))}
    </>
  );
}

export function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </>
  );
}
