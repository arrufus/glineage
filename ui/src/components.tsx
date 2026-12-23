import { useEffect, useState } from "react";
import { api, ApiError } from "./api/client";
import { Link, withQuery } from "./routing";

/** Mark when a page first shows its document, as the graph marks its first draw, for the browser tests' timing and any
 * page monitor. */
export function useShownMark(name: string, shown: boolean) {
  useEffect(() => {
    if (shown) performance.mark(name);
  }, [name, shown]);
}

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

// A page read at a checkpoint names it. Schedule runs and deliveries are service records, read at none.
type Page<T> = { checkpoint?: number; items: T[]; cursor?: string };
type Paged = { checkpoint?: number; cursor?: string };

/** Read a paged list. Later pages load when asked, each continuing after the last item shown. A document that lists
 * its items under another name, as impact lists consumers, says how to pick them. */
export function usePages<T, P extends Paged = Page<T>>(path: string,
  pick: (page: P) => T[] = (page) => (page as unknown as Page<T>).items) {
  const first = useApi<P>(path);
  const [more, setMore] = useState<{ path: string; items: T[]; cursor?: string; loading?: boolean; error?: string } | null>(null);
  const extra = more?.path === path ? more : null;
  const cursor = extra ? extra.cursor : first.data?.cursor;
  const loadMore = () => {
    if (!cursor) return;
    setMore({ path, items: extra?.items ?? [], cursor, loading: true });
    api<P>(withQuery(path, { cursor }))
      .then((page) => setMore({ path, items: [...(extra?.items ?? []), ...pick(page)], cursor: page.cursor }))
      .catch((reason: ApiError) => setMore({ path, items: extra?.items ?? [], cursor, error: reason.message }));
  };
  return {
    items: first.data ? [...pick(first.data), ...(extra?.items ?? [])] : undefined,
    checkpoint: first.data?.checkpoint,
    first: first.data,
    error: first.error ?? extra?.error,
    refreshing: first.refreshing,
    more: Boolean(cursor),
    loading: Boolean(extra?.loading),
    loadMore,
  };
}

/** The control that loads a list's next page, and says how many are shown. */
export function ShowMore({ pages, what }: { pages: { items?: unknown[]; more: boolean; loading: boolean; loadMore: () => void };
  what: string }) {
  if (!pages.items) return null;
  return (
    <p className="more">
      <span aria-live="polite">{pages.items.length} {what} shown{pages.more ? ", and there are more" : ""}.</span>{" "}
      {pages.more && (
        <button type="button" onClick={pages.loadMore} disabled={pages.loading}>
          {pages.loading ? "Loading…" : `Show more ${what}`}
        </button>
      )}
    </p>
  );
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
