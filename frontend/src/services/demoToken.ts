/** Demo-access token storage for protected demo-control endpoints.
 *
 * sessionStorage ONLY: the token never touches localStorage, cookies,
 * URLs, query parameters, logs, analytics, or source code, and it
 * disappears when the browser session ends. The saved value is never
 * rendered back to the UI.
 */
const KEY = "sepsis.demoToken";

function storage(): Storage | null {
  try {
    return typeof sessionStorage !== "undefined" ? sessionStorage : null;
  } catch {
    return null;
  }
}

/** The stored token, or null when none is saved. */
export function getDemoToken(): string | null {
  const s = storage();
  if (!s) return null;
  try {
    const v = s.getItem(KEY);
    return v && v.trim() ? v : null;
  } catch {
    return null;
  }
}

/** Persist the token for this browser session. Returns false when the
 *  value is empty or storage is unavailable. */
export function setDemoToken(token: string): boolean {
  const s = storage();
  const t = token.trim();
  if (!s || !t) return false;
  try {
    s.setItem(KEY, t);
    return true;
  } catch {
    return false;
  }
}

/** Remove the stored token. */
export function clearDemoToken(): void {
  try {
    storage()?.removeItem(KEY);
  } catch {
    /* storage unavailable */
  }
}

/** Whether a token is currently stored. */
export function hasDemoToken(): boolean {
  return getDemoToken() !== null;
}
