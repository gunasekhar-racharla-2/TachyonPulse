/**
 * Process-memory token store for bearer access tokens.
 * Tokens are intentionally never persisted to localStorage, sessionStorage, or URLs.
 */

type UnauthorizedListener = (reason: string) => void;

let inMemoryAccessToken: string | null = null;
let inMemoryExpiresAtMs: number | null = null;
let unauthorizedListener: UnauthorizedListener | null = null;

export function setInMemoryAuthToken(token: string | null, expiresAtIso?: string | null): void {
  inMemoryAccessToken = token && token.trim() ? token.trim() : null;
  if (inMemoryAccessToken && expiresAtIso) {
    const parsed = Date.parse(expiresAtIso);
    inMemoryExpiresAtMs = Number.isFinite(parsed) ? parsed : null;
  } else {
    inMemoryExpiresAtMs = null;
  }
}

export function getInMemoryAuthToken(): string | null {
  if (!inMemoryAccessToken) {
    return null;
  }
  if (inMemoryExpiresAtMs !== null && Date.now() >= inMemoryExpiresAtMs) {
    return null;
  }
  return inMemoryAccessToken;
}

export function clearInMemoryAuthToken(): void {
  inMemoryAccessToken = null;
  inMemoryExpiresAtMs = null;
}

export function registerUnauthorizedHandler(listener: UnauthorizedListener | null): void {
  unauthorizedListener = listener;
}

export function notifyUnauthorizedSession(reason: string): void {
  clearInMemoryAuthToken();
  unauthorizedListener?.(reason);
}
