import type { Metadata } from "next";
import Nav from "@/components/Nav";
import AuthGate from "@/components/AuthGate";
import "./globals.css";

export const metadata: Metadata = {
  title: "Aaroh — Autonomous Financial Intelligence",
  description: "Paper research and reasoning dashboard for Indian equities.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <Nav />
        <AuthGate>{children}</AuthGate>
      </body>
    </html>
  );
}
