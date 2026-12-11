import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Aaroh — Autonomous Financial Intelligence",
  description: "Paper research and reasoning dashboard for Indian equities.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <div className="app">
          <div className="topbar">
            <div className="brand">
              <span className="name">Aaroh</span>
              <span className="tag">Autonomous Financial Intelligence</span>
            </div>
            <span className="spacer" />
            <nav className="nav">
              <a href="/">Overview</a>
              <a href="/legacy/index.html">Legacy dashboard</a>
            </nav>
          </div>
          {children}
          <div className="tiny muted" style={{ marginTop: 32, borderTop: "1px solid var(--line)", paddingTop: 12 }}>
            Paper research only — nothing here places a real order. Data via the Aaroh API (Render) · dashboard on Vercel.
          </div>
        </div>
      </body>
    </html>
  );
}
