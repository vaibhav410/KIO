/**
 * Brand constants shared by the marketing pages and the signed-in shell.
 *
 * These are public and static, so they live here rather than in an env var - the only
 * browser-exposed variables are NEXT_PUBLIC_API_URL and the Clerk publishable key.
 */
export const AUTHOR = "Vaibhav Kumar Kanojia";
export const GITHUB_URL = "https://github.com/vaibhav410";

/**
 * The public site origin, for canonical URLs, the sitemap and social previews. Change it when
 * KIO moves to its own domain - it is the only place the production hostname is written.
 */
export const SITE_URL = "https://kio-six.vercel.app";
