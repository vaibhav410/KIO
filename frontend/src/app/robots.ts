import type { MetadataRoute } from "next";

import { SITE_URL } from "@/lib/brand";

/** Public marketing pages are crawlable; the signed-in app is not (it only redirects to sign-in). */
export default function robots(): MetadataRoute.Robots {
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: [
        "/dashboard",
        "/repos",
        "/pulls",
        "/reviews",
        "/docs",
        "/reports",
        "/settings",
        "/security",
        "/dev-preview",
      ],
    },
    sitemap: `${SITE_URL}/sitemap.xml`,
  };
}
