"use client";
import { useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { api, getToken, clearToken } from "@/lib/api";

type Status = "loading" | "ok" | "down";

const LINKS = [
  { href: "/", label: "Overview", match: (p: string) => p === "/" || p === "" },
  { href: "/legacy/index.html", label: "Legacy dashboard", match: (p: string) => p.startsWith("/legacy") },
];

export default function Nav() {
  const pathname = usePathname() || "/";
  const router = useRouter();
  const [status, setStatus] = useState<Status>("loading");
  const [authed, setAuthed] = useState(false);

  useEffect(() => {
    setAuthed(!!getToken());
  }, [pathname]);

  useEffect(() => {
    if (pathname === "/login") return;
    let alive = true;
    const check = async () => {
      try {
        await Promise.race([
          api.authStatus(), // fast, unauthenticated liveness probe
          new Promise((_, rej) => setTimeout(() => rej(new Error("timeout")), 5000)),
        ]);
        if (alive) setStatus("ok");
      } catch {
        if (alive) setStatus("down");
      }
    };
    check();
    const id = setInterval(check, 20000);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, []);

  const state = status === "ok" ? "ok" : status === "down" ? "down" : "";
  const label = status === "ok" ? "Live" : status === "down" ? "Offline" : "…";

  if (pathname === "/login") return null;

  function signOut() {
    clearToken();
    router.replace("/login");
  }

  return (
    <div className="topbar">
      <div className="topbar-inner">
        <a className="brand" href="/" aria-label="Aaroh home">
          <svg className="logomark" viewBox="0 0 24 24" aria-hidden="true">
            <rect width="24" height="24" rx="7" fill="var(--accent)" />
            <path d="M6.5 16.5 11 12l3 2.5L17.5 8" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <span className="brandtext">
            <span className="name">Aaroh</span>
            <span className="tag">Autonomous Financial Intelligence</span>
          </span>
        </a>
        <nav className="nav">
          {LINKS.map((l) => {
            const active = l.match(pathname);
            return (
              <a
                key={l.href}
                href={l.href}
                className={active ? "active" : ""}
                aria-current={active ? "page" : undefined}
              >
                {l.label}
              </a>
            );
          })}
        </nav>
        <span className="spacer" />
        <div className="navright">
          {authed && (
            <button className="signout" onClick={signOut} title="Sign out">
              Sign out
            </button>
          )}
          <span
            className={`statuspill ${state}`}
            title={status === "ok" ? "Backend reachable" : status === "down" ? "Backend unreachable" : "Checking…"}
          >
            <span className="statusdot" />
            {label}
          </span>
        </div>
      </div>
    </div>
  );
}