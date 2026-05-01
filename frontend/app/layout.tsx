import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Omnissiah",
  description: "Multi-agent AI development orchestrator",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">
        <header className="border-b px-6 py-3">
          <h1 className="text-lg font-semibold">Omnissiah</h1>
        </header>
        <main className="px-6 py-6">{children}</main>
      </body>
    </html>
  );
}
