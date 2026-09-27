import type { NextConfig } from "next";

/**
 * Content Security Policy.
 *
 * Every origin here was observed, not guessed: the policy was first shipped in Report-Only
 * mode and a browser walked the public pages plus the signed-in shell, and only the origins
 * the browser actually asked for were added.
 *
 * - The API origin comes from the build's own NEXT_PUBLIC_API_URL, so local, preview and
 *   production each allow their own backend and nothing else.
 * - Clerk serves its script, its API and its bot-protection frame from its own hosts.
 * - 'unsafe-inline' for scripts is required by Next.js, which inlines the hydration
 *   bootstrap. Removing it needs per-request nonces, which Vercel's static routes cannot
 *   carry; frame-ancestors, base-uri, form-action and object-src carry the real weight here.
 *
 * Set CSP_REPORT_ONLY=1 to report violations instead of blocking them - the way to test a
 * change to this policy without risking the live site.
 */
const API_ORIGIN = (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/$/, "");
const CLERK = "https://*.clerk.accounts.dev";

const contentSecurityPolicy = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline' ${CLERK} https://challenges.cloudflare.com`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob: https://img.clerk.com https://avatars.githubusercontent.com",
  "font-src 'self' data:",
  `connect-src 'self' ${API_ORIGIN} ${CLERK} https://clerk-telemetry.com`.replace(/\s+/g, " "),
  `frame-src ${CLERK} https://challenges.cloudflare.com`,
  "worker-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
  "upgrade-insecure-requests",
].join("; ");

const cspHeaderName =
  process.env.CSP_REPORT_ONLY === "1"
    ? "Content-Security-Policy-Report-Only"
    : "Content-Security-Policy";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  images: {
    remotePatterns: [{ protocol: "https", hostname: "avatars.githubusercontent.com" }],
  },
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "X-Frame-Options", value: "DENY" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: cspHeaderName, value: contentSecurityPolicy },
        ],
      },
    ];
  },
};

export default nextConfig;
