import { createContext, useContext } from "react";

export const BASE = "/ui";

export type Navigate = (path: string, replace?: boolean) => void;
export const NavigationContext = createContext<Navigate>(() => undefined);

export function useNavigate() {
  return useContext(NavigationContext);
}

/** A link inside the interface. It changes the page without reloading, which would end the session held in memory. */
export function Link({ to, children, ...rest }: { to: string; children: React.ReactNode } &
  Omit<React.AnchorHTMLAttributes<HTMLAnchorElement>, "href">) {
  const navigate = useNavigate();
  return (
    <a
      {...rest}
      href={BASE + to}
      onClick={(event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
        event.preventDefault();
        navigate(to);
      }}
    >
      {children}
    </a>
  );
}

export function query(name: string) {
  return new URLSearchParams(window.location.search).get(name);
}

export function withQuery(path: string, params: Record<string, string | null | undefined>) {
  const present = Object.entries(params).filter((entry): entry is [string, string] => Boolean(entry[1]));
  return present.length ? `${path}?${new URLSearchParams(present)}` : path;
}
