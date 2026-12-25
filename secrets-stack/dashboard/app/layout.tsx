import type { ReactNode } from "react";
import "./globals.css";

export const metadata = {
  title: "Secrets Dashboard",
  description: "Repository secrets, prompts and scripts for the Factory's sandboxes.",
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <header className="site">
          <strong>Secrets Dashboard</strong>
          <nav aria-label="Main">
            <a href="/">Repositories</a>
            <a href="/keys">Keys</a>
            <a href="/changes">Changes</a>
          </nav>
        </header>
        <main>{children}</main>
      </body>
    </html>
  );
}
