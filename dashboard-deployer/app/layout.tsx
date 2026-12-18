import type { Metadata, Viewport } from "next";
import { ServiceWorkerRegistration } from "@/components/pwa/service-worker-registration";
import "./globals.css";

export const metadata: Metadata = {
  title: "Deployment Dashboard",
  description:
    "Standalone deployment console for Factory Dashboard, Resources Dashboard, and Factory Docs (GitHub main)",
  applicationName: "Deployment Dashboard",
  // iPhone and iPad home-screen apps take their name and touch icon from these tags, not from the manifest (ADR 0213).
  appleWebApp: { capable: true, title: "Deployment", statusBarStyle: "default" },
  // Older iOS home-screen apps read only the Apple-prefixed name, which Next does not emit from `capable` (ADR 0213).
  other: { "apple-mobile-web-app-capable": "yes" },
  icons: { apple: "/icons/apple-touch-icon.png" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#f5f0e8",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en" className="h-full bg-canvas text-ink">
      <body className="min-h-full font-sans antialiased bg-canvas text-ink selection:bg-primary selection:text-on-primary">
        <ServiceWorkerRegistration />
        {children}
      </body>
    </html>
  );
}
