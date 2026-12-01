import { InMemoryWebStorage, UserManager, WebStorageStateStore } from "oidc-client-ts";
import { api, setToken, type Returned } from "./api/client";

export type SignInOptions = Returned<"/api/v1/sign-in">;
export type SignInIssuer = SignInOptions["issuers"][number];
export type LocalPrincipal = Returned<"/api/v1/local-sign-in">["principals"][number];

// Which issuer a redirect is for. It holds no token, and it lasts only until the redirect comes back.
const CHOSEN = "glineage.signInIssuer";

function manager(issuer: SignInIssuer) {
  return new UserManager({
    authority: issuer.issuer,
    client_id: issuer.clientId,
    redirect_uri: `${window.location.origin}/ui/callback`,
    response_type: "code",
    scope: issuer.scope,
    extraQueryParams: issuer.parameters,
    // Tokens stay in memory. Only the state of one redirect, which the PKCE verifier needs, uses session storage.
    userStore: new WebStorageStateStore({ store: new InMemoryWebStorage() }),
    stateStore: new WebStorageStateStore({ store: window.sessionStorage }),
    automaticSilentRenew: false,
    loadUserInfo: false,
  });
}

export async function startSignIn(issuer: SignInIssuer, returnTo: string) {
  sessionStorage.setItem(CHOSEN, issuer.issuer);
  await manager(issuer).signinRedirect({ state: { returnTo } });
}

/** Finish a redirect from the issuer and keep its access token. Returns the path the sign-in started from. */
export async function completeSignIn(options: SignInOptions): Promise<string> {
  const chosen = options.issuers.find((item) => item.issuer === sessionStorage.getItem(CHOSEN));
  sessionStorage.removeItem(CHOSEN);
  if (!chosen) throw new Error("This sign-in didn't start from this page. Sign in again.");
  const user = await manager(chosen).signinRedirectCallback();
  setToken(user.access_token);
  return (user.state as { returnTo?: string } | undefined)?.returnTo ?? "/";
}

export async function localSignIn(subject: string) {
  const signed = await api<{ token: string }>("/api/v1/local-sign-in", {
    method: "POST",
    body: JSON.stringify({ subject }),
  });
  setToken(signed.token);
}

export function localPrincipals() {
  return api<Returned<"/api/v1/local-sign-in">>("/api/v1/local-sign-in");
}

export function signOut() {
  setToken(null);
}
