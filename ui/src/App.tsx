import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, whenSignInEnds, type Returned, type Session } from "./api/client";
import {
  completeSignIn, localPrincipals, localSignIn, signOut, startSignIn, type LocalPrincipal, type SignInOptions,
} from "./auth";
import { BASE, NavigationContext, SessionContext } from "./routing";
import { match, ROUTES } from "./routes";

function currentPath() {
  const path = window.location.pathname.startsWith(BASE) ? window.location.pathname.slice(BASE.length) : "/";
  return path || "/";
}

type State =
  | { kind: "loading" }
  | { kind: "failed"; message: string }
  | { kind: "signedOut"; options: SignInOptions; principals: LocalPrincipal[]; returnTo: string; notice?: string }
  | { kind: "signedIn"; session: Session };

// A redirect from the issuer is completed once, even if the component mounts twice.
let completing: Promise<string> | null = null;

export function App() {
  const [state, setState] = useState<State>({ kind: "loading" });
  const [path, setPath] = useState(currentPath);

  const navigate = useCallback((next: string, replace = false) => {
    const url = BASE + (next === "/" ? "/" : next);
    if (replace) window.history.replaceState(null, "", url);
    else window.history.pushState(null, "", url);
    // The path keeps its query, so a page reading it renders again when only the query changes.
    setPath(currentPath() + window.location.search);
  }, []);

  useEffect(() => {
    const onPop = () => setPath(currentPath() + window.location.search);
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const signedOut = useCallback(async (notice?: string, returnTo = "/") => {
    const options = await api<SignInOptions>("/api/v1/sign-in");
    const principals = options.localSignIn ? (await localPrincipals()).principals : [];
    setState({ kind: "signedOut", options, principals, returnTo, notice });
  }, []);

  // A token the API no longer accepts, as when it expires, leads to signing in again and back to the same page.
  useEffect(() => {
    whenSignInEnds(() => {
      signedOut("Your sign-in has expired. Sign in again to return to this page.",
        currentPath() + window.location.search).catch((reason: Error) => setState({ kind: "failed", message: reason.message }));
    });
    return () => whenSignInEnds(null);
  }, [signedOut]);

  const signedIn = useCallback(async () => {
    setState({ kind: "signedIn", session: await api<Returned<"/api/v1/session">>("/api/v1/session") });
  }, []);

  useEffect(() => {
    const start = async () => {
      if (currentPath() === "/callback") {
        const options = await api<SignInOptions>("/api/v1/sign-in");
        completing ??= completeSignIn(options);
        const returnTo = await completing;
        await signedIn();
        navigate(returnTo, true);
      } else {
        // The query comes too, since an edge's address is in it.
        await signedOut(undefined, currentPath() + window.location.search);
      }
    };
    start().catch((reason: Error) => {
      if (reason instanceof ApiError && reason.status === 403) {
        signedOut("Your account signed in, but GLineage has no grants for it. Ask an operator to add them.");
      } else {
        setState({ kind: "failed", message: reason.message });
      }
    });
  }, [navigate, signedIn, signedOut]);

  if (state.kind === "loading") return <p aria-live="polite">Loading GLineage…</p>;
  if (state.kind === "failed") {
    return (
      <main id="main">
        <h1>GLineage couldn't start</h1>
        <p role="alert">{state.message}</p>
      </main>
    );
  }
  if (state.kind === "signedOut") {
    return (
      <SignIn
        state={state}
        onLocal={async (subject) => {
          await localSignIn(subject);
          await signedIn();
          navigate(state.returnTo === "/callback" ? "/" : state.returnTo, true);
        }}
      />
    );
  }
  return (
    <NavigationContext.Provider value={navigate}>
      <SessionContext.Provider value={state.session}>
        <Shell
          session={state.session}
          path={path.split("?")[0]}
          navigate={navigate}
          onSignOut={() => {
            signOut();
            navigate("/", true);
            signedOut("You signed out.");
          }}
        />
      </SessionContext.Provider>
    </NavigationContext.Provider>
  );
}

function SignIn({ state, onLocal }: {
  state: Extract<State, { kind: "signedOut" }>;
  onLocal: (subject: string) => Promise<void>;
}) {
  const [error, setError] = useState<string | null>(null);
  const heading = useFocus("Sign in");
  const { options, principals } = state;
  return (
    <main id="main" className="sign-in">
      <h1 ref={heading} tabIndex={-1}>Sign in to GLineage</h1>
      {state.notice && <p role="status">{state.notice}</p>}
      {error && <p role="alert">{error}</p>}
      {options.issuers.map((issuer) => (
        <p key={issuer.issuer}>
          <button type="button" onClick={() => startSignIn(issuer, state.returnTo).catch((reason: Error) => setError(reason.message))}>
            Sign in with {issuer.label}
          </button>
        </p>
      ))}
      {options.localSignIn && (
        <section aria-labelledby="local-sign-in">
          <h2 id="local-sign-in">Development sign-in</h2>
          <p>This service runs with development tokens. Choose a principal from its auth file.</p>
          <ul className="principals">
            {principals.map((principal) => (
              <li key={principal.subject}>
                <button type="button" onClick={() => onLocal(principal.subject).catch((reason: Error) => setError(reason.message))}>
                  Sign in as {principal.subject}
                </button>{" "}
                <span className="grants">{principal.permissions.join(", ") || "no grants"}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {!options.issuers.length && !options.localSignIn && (
        <p>This service has no browser sign-in configured. An operator can add one to its auth file.</p>
      )}
    </main>
  );
}

function useFocus(title: string) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    document.title = `${title} · GLineage`;
    heading.current?.focus();
  }, [title]);
  return heading;
}

function Shell({ session, path, navigate, onSignOut }: {
  session: Session;
  path: string;
  navigate: (path: string, replace?: boolean) => void;
  onSignOut: () => void;
}) {
  const granted = (permission: string) => session.permissions.includes(permission);
  const entries = ROUTES.filter((route) => route.nav && granted(route.permission)
    && (!route.forParties || session.partyIds.length > 0));
  const found = match(path);
  useEffect(() => {
    if (path === "/" && entries.length) navigate(entries[0].path as string, true);
  }, [path, entries, navigate]);

  let title: string;
  let body: React.JSX.Element;
  if (path === "/" && !entries.length) {
    title = "Nothing to show";
    body = <p>You're signed in as {session.subject}, but your grants don't include any screen in this interface.</p>;
  } else if (found && granted(found.route.permission)) {
    title = found.route.title;
    body = found.route.render(found.params);
  } else if (found) {
    title = "Not available";
    body = <p>Your grants don't include {found.route.title.toLowerCase()}.</p>;
  } else {
    title = "Page not found";
    body = <p>There is no page at this address.</p>;
  }
  return (
    <>
      <a className="skip" href="#main">Skip to content</a>
      <header>
        <p className="brand">GLineage</p>
        {entries.length > 0 && (
          <nav aria-label="Screens">
            <ul>
              {entries.map((item) => (
                <li key={item.section}>
                  <a
                    href={BASE + item.section}
                    aria-current={found?.route.section === item.section ? "page" : undefined}
                    onClick={(event) => {
                      event.preventDefault();
                      navigate(item.section);
                    }}
                  >
                    {item.nav}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
        )}
        <p className="who">
          Signed in as <strong>{session.name ?? session.subject}</strong>
          {session.partyIds.length > 0 && <>, for {session.partyIds.join(", ")}</>}{" "}
          <button type="button" onClick={onSignOut}>Sign out</button>
        </p>
      </header>
      <Page key={path} title={title}>{body}</Page>
    </>
  );
}

function Page({ title, children }: { title: string; children: React.ReactNode }) {
  const heading = useFocus(title);
  return (
    <main id="main">
      <h1 ref={heading} tabIndex={-1}>{title}</h1>
      {children}
    </main>
  );
}
