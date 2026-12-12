"use client";
import { useEffect, useState, type ReactNode } from "react";
import { usePathname, useRouter } from "next/navigation";
import { api, getToken, clearToken } from "@/lib/api";

type State = "checking" | "in" | "out";

export default function AuthGate({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [state, setState] = useState<State>("checking");

  useEffect(() => {
    if (pathname === "/login") {
      setState("in");
      return;
    }
    let alive = true;
    const check = async () => {
      if (!alive) return;
      if (!getToken()) {
        setState("out");
        return;
      }
      try {
        const s = await api.authStatus();
        if (!alive) return;
        if (s.authed) {
          setState("in");
        } else {
          clearToken();
          setState("out");
        }
      } catch {
        // old backend (no /api/auth/status) or unreachable — don't lock the user out
        if (alive) setState("in");
      }
    };
    check();
    return () => {
      alive = false;
    };
  }, [pathname]);

  useEffect(() => {
    if (state === "out" && pathname !== "/login") router.replace("/login");
  }, [state, pathname, router]);

  useEffect(() => {
    const onUnauthorized = () => {
      clearToken();
      router.replace("/login");
    };
    window.addEventListener("aaroh:unauthorized", onUnauthorized);
    return () => window.removeEventListener("aaroh:unauthorized", onUnauthorized);
  }, [router]);

  if (pathname === "/login") return <>{children}</>;
  if (state !== "in") {
    return (
      <div style={{ minHeight: "60vh", display: "grid", placeItems: "center", color: "var(--muted)", fontSize: 13 }}>
        <span className="row">
          <span className="statusdot" /> Checking session…
        </span>
      </div>
    );
  }
  return (
    <div className="app">
      {children}
      <div className="tiny muted" style={{ marginTop: 32, borderTop: "1px solid var(--line)", paddingTop: 12 }}>
        Paper research only — nothing here places a real order. Data via the Aaroh API (Render) · dashboard on Vercel.
      </div>
    </div>
  );
}