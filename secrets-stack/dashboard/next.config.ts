import type { NextConfig } from "next";

// Hosted on Vercel. The Secrets Store API is reached through SECRETS_API_ORIGIN at request time, so the
// build needs no host configuration.
const nextConfig: NextConfig = {
  reactStrictMode: true,
};

export default nextConfig;
