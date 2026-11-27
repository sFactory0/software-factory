import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Resources Dashboard",
  description: "Software Factory persistence dashboard for PostgreSQL databases and SeaweedFS object storage",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-canvas text-ink antialiased">
        {children}
      </body>
    </html>
  );
}
