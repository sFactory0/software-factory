import type { MetadataRoute } from "next";

// The installable identity of the Factory Dashboard (ADR 0213). The icons are the PNG set in public/icons;
// the maskable icon keeps its glyph inside the launcher's safe zone.
export default function manifest(): MetadataRoute.Manifest {
  return {
    id: "/",
    name: "Factory Dashboard",
    short_name: "Factory",
    description:
      "Software Factory dashboard for Builder Workspaces, sandboxes, snapshots, and Scratchpad",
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
