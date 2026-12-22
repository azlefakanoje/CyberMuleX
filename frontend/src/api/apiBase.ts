/**
 * Validation of VITE_API_BASE_URL for deployed builds (used by vite.config.ts at build time).
 * Locally the variable stays empty and /api is proxied by Vite; on Vercel it must be the API's
 * public https origin, e.g. https://cybermulex-api.onrender.com (no path, no trailing slash needed).
 */
export function deployedApiBaseError(value: string | undefined): string | null {
  const raw = (value ?? "").trim().replace(/\/+$/, "");
  if (!raw) return "VITE_API_BASE_URL is not set. Set it to the API's https origin, e.g. https://cybermulex-api.onrender.com.";
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    return "VITE_API_BASE_URL is not a valid URL.";
  }
  if (url.protocol !== "https:") return "VITE_API_BASE_URL must use https.";
  if (["localhost", "127.0.0.1", "0.0.0.0", "[::1]"].includes(url.hostname)) return "VITE_API_BASE_URL must not point to localhost.";
  if (url.pathname !== "/" || url.search || url.hash || url.username || url.password) {
    return "VITE_API_BASE_URL must be an origin only (no path, query or credentials); the app adds /api/... itself.";
  }
  return null;
}
