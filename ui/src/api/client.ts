import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type Session = Schemas["Session"];
export type IssuedReportSummary = Schemas["IssuedReportSummary"];
/** A finding revision. The contract's anyOf, which says it names an edge or an agreement, generates as unknown. */
export type FindingRevision = {
  id: string; reportId: string; edge?: Schemas["Edge"]; agreement?: Schemas["AgreementReference"];
  code: Schemas["FindingCode"]; status: "issued" | "withdrawn"; supersedesId?: string; reason?: string;
};
/** The JSON body a GET path returns, from the OpenAPI contract. */
export type Returned<P extends keyof paths> = paths[P] extends {
  get: { responses: { 200: { content: { "application/json": infer Body } } } };
}
  ? Body
  : never;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

// The bearer token lives only in this module's memory, never in browser storage.
let bearer: string | null = null;

export function setToken(token: string | null) {
  bearer = token;
}

// Told when the API stops accepting the token, as when it expires. The interface never renews a token silently.
let signInEnded: (() => void) | null = null;

export function whenSignInEnds(handler: (() => void) | null) {
  signInEnded = handler;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (bearer) headers.set("Authorization", `Bearer ${bearer}`);
  if (init.body) headers.set("Content-Type", "application/json");
  const response = await fetch(path, { ...init, headers });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && bearer) {
      bearer = null;
      signInEnded?.();
    }
    throw new ApiError(response.status, body.code ?? "error", body.message ?? response.statusText);
  }
  return body as T;
}

/** Fetch a file the API makes, such as a register's export, with the session's token, and the name the API gives it. */
export async function apiFile(path: string): Promise<{ name: string; blob: Blob }> {
  const headers = new Headers();
  if (bearer) headers.set("Authorization", `Bearer ${bearer}`);
  const response = await fetch(path, { headers });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    if (response.status === 401 && bearer) {
      bearer = null;
      signInEnded?.();
    }
    throw new ApiError(response.status, body.code ?? "error", body.message ?? response.statusText);
  }
  const name = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") ?? "")?.[1] ?? "export";
  return { name, blob: await response.blob() };
}
