import type { MetadataRoute } from "next";

// The installable identity of the Deployment Dashboard (ADR 0213, 2026-12-18 amendment). The icons are the
// PNG set in public/icons; the maskable icon keeps its glyph inside the launcher's safe zone.
export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "Deployment Dashboard",
    short_name: "Deployment",
    description:
      "Software Factory deployment console for the Core Factory Stack, Resources Dashboard, Factory Docs, and Staging Factory",
    start_url: "/",
    scope: "/",
    display: "standalone",
    background_color: "#faf9f5",
    theme_color: "#f5f0e8",
    icons: [
      { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
      { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
      {
        src: "/icons/icon-maskable-512.png",
        sizes: "512x512",
        type: "image/png",
        purpose: "maskable",
      },
    ],
  };
}
