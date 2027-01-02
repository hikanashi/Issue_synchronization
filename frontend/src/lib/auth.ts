/**
 * Amazon Cognito Hosted UI client using OAuth2 Authorization Code Flow + PKCE (S256).
 *
 * Uses native Web Crypto API (zero external SDK bloat) and persists transient PKCE
 * state in sessionStorage and tokens in localStorage.
 * When NEXT_PUBLIC_DEV_AUTH=true (Docker Compose local mode), provides a simple
 * offline dev session issuing `dev:<email>` bearer tokens.
 */

const SESSION_STORAGE_KEY = "issue_sync_cognito_session";
const PKCE_VERIFIER_KEY = "issue_sync_pkce_verifier";
const OAUTH_STATE_KEY = "issue_sync_oauth_state";
const RETURN_TO_KEY = "issue_sync_return_to";
const CALLBACK_PATH = "/auth/callback/";
const OAUTH_SCOPE = "openid email profile";
export const AUTH_SESSION_CLEARED_EVENT = "issue-sync-auth-cleared";

export interface AuthSession {
  idToken: string;
  accessToken: string;
  refreshToken?: string;
  expiresAt: number; // epoch ms
  email: string;
}

const COGNITO_DOMAIN = (process.env.NEXT_PUBLIC_COGNITO_DOMAIN || "").replace(/\/$/, "");
const COGNITO_CLIENT_ID = process.env.NEXT_PUBLIC_COGNITO_CLIENT_ID || "";
const LOGIN_UNAVAILABLE =
  "現在ログインできません。時間をおいても解決しない場合は、管理者にお問い合わせください。";
const DEV_AUTH = process.env.NEXT_PUBLIC_DEV_AUTH === "true";

export function isDevAuthEnabled(): boolean {
  return DEV_AUTH;
}

function getCallbackUrl(): string {
  return `${window.location.origin}${CALLBACK_PATH}`;
}

function hostedUiUrl(path: string, params: URLSearchParams): string {
  return `${COGNITO_DOMAIN}${path}?${params.toString()}`;
}

function base64UrlEncode(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function generateRandomToken(byteLength = 32): string {
  const bytes = new Uint8Array(byteLength);
  window.crypto.getRandomValues(bytes);
  return base64UrlEncode(bytes);
}

async function generateCodeChallenge(codeVerifier: string): Promise<string> {
  const encoder = new TextEncoder();
  const data = encoder.encode(codeVerifier);
  const digest = await window.crypto.subtle.digest("SHA-256", data);
  return base64UrlEncode(new Uint8Array(digest));
}

function decodeJwtPayload(token: string): Record<string, unknown> {
  try {
    const base64Url = token.split(".")[1] || "";
    const base64 = base64Url.replace(/-/g, "+").replace(/_/g, "/");
    const json = decodeURIComponent(
      atob(base64)
        .split("")
        .map((c) => "%" + ("00" + c.charCodeAt(0).toString(16)).slice(-2))
        .join("")
    );
    return JSON.parse(json) as Record<string, unknown>;
  } catch {
    return {};
  }
}

export function getStoredSession(): AuthSession | null {
  if (typeof window === "undefined") return null;
  const raw = window.localStorage.getItem(SESSION_STORAGE_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as AuthSession;
  } catch {
    return null;
  }
}

function saveSession(session: AuthSession): void {
  if (typeof window !== "undefined") {
    window.localStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(session));
  }
}

export function clearSession(): void {
  if (typeof window !== "undefined") {
    window.localStorage.removeItem(SESSION_STORAGE_KEY);
    window.dispatchEvent(new CustomEvent(AUTH_SESSION_CLEARED_EVENT));
  }
}

function clearPkceState(): void {
  if (typeof window !== "undefined") {
    window.sessionStorage.removeItem(PKCE_VERIFIER_KEY);
    window.sessionStorage.removeItem(OAUTH_STATE_KEY);
    window.sessionStorage.removeItem(RETURN_TO_KEY);
  }
}

function sanitizeReturnTo(path?: string): string {
  if (!path || !path.startsWith("/") || path.startsWith("//") || path.startsWith("/auth/callback")) {
    return "/";
  }
  return path;
}

export function devSignIn(email: string): AuthSession {
  const cleanEmail = email.trim() || "customer@example.com";
  const session: AuthSession = {
    idToken: `dev:${cleanEmail}`,
    accessToken: `dev:${cleanEmail}`,
    expiresAt: Date.now() + 86_400_000,
    email: cleanEmail,
  };
  saveSession(session);
  return session;
}

export async function startHostedUiLogin(returnTo?: string): Promise<void> {
  if (typeof window === "undefined") return;
  if (!COGNITO_DOMAIN || !COGNITO_CLIENT_ID) {
    console.error("NEXT_PUBLIC_COGNITO_DOMAIN or NEXT_PUBLIC_COGNITO_CLIENT_ID is not set.");
    throw new Error(LOGIN_UNAVAILABLE);
  }

  const codeVerifier = generateRandomToken(32);
  const codeChallenge = await generateCodeChallenge(codeVerifier);
  const state = generateRandomToken(24);
  const safeReturnTo = sanitizeReturnTo(returnTo);

  window.sessionStorage.setItem(PKCE_VERIFIER_KEY, codeVerifier);
  window.sessionStorage.setItem(OAUTH_STATE_KEY, state);
  window.sessionStorage.setItem(RETURN_TO_KEY, safeReturnTo);

  const params = new URLSearchParams({
    response_type: "code",
    client_id: COGNITO_CLIENT_ID,
    redirect_uri: getCallbackUrl(),
    scope: OAUTH_SCOPE,
    code_challenge_method: "S256",
    code_challenge: codeChallenge,
    state,
  });

  window.location.assign(hostedUiUrl("/oauth2/authorize", params));
}

export async function completeHostedUiCallback(
  code: string,
  state: string | null
): Promise<{ session: AuthSession; returnTo: string }> {
  if (!COGNITO_DOMAIN || !COGNITO_CLIENT_ID) {
    console.error("NEXT_PUBLIC_COGNITO_DOMAIN or NEXT_PUBLIC_COGNITO_CLIENT_ID is not set.");
    throw new Error(LOGIN_UNAVAILABLE);
  }

  const expectedState = window.sessionStorage.getItem(OAUTH_STATE_KEY);
  const codeVerifier = window.sessionStorage.getItem(PKCE_VERIFIER_KEY);
  const returnTo = sanitizeReturnTo(window.sessionStorage.getItem(RETURN_TO_KEY) || "/");

  if (!expectedState || !state || state !== expectedState) {
    clearPkceState();
    throw new Error("ログインの有効期限が切れました。もう一度お試しください。");
  }
  if (!codeVerifier) {
    clearPkceState();
    throw new Error("ログインの有効期限が切れました。もう一度お試しください。");
  }

  const body = new URLSearchParams({
    grant_type: "authorization_code",
    client_id: COGNITO_CLIENT_ID,
    code,
    redirect_uri: getCallbackUrl(),
    code_verifier: codeVerifier,
  });

  const resp = await fetch(`${COGNITO_DOMAIN}/oauth2/token`, {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body: body.toString(),
  });

  clearPkceState();

  const data = (await resp.json()) as Record<string, unknown>;
  if (!resp.ok || !data.id_token) {
    const errMsg = String(
      data.error_description || data.error || "ログインに失敗しました。もう一度お試しください。"
    );
    throw new Error(errMsg);
  }

  const idToken = String(data.id_token);
  const accessToken = String(data.access_token || "");
  const refreshToken = data.refresh_token ? String(data.refresh_token) : undefined;
  const expiresIn = Number(data.expires_in || 3600);
  const payload = decodeJwtPayload(idToken);

  const session: AuthSession = {
    idToken,
    accessToken,
    refreshToken,
    expiresAt: Date.now() + (expiresIn - 60) * 1000,
    email: String(payload.email || payload["cognito:username"] || ""),
  };
  saveSession(session);
  return { session, returnTo };
}

export async function restoreValidSession(): Promise<AuthSession | null> {
  const token = await getValidIdToken();
  if (!token) return null;
  return getStoredSession();
}

export async function getValidIdToken(): Promise<string | null> {
  const current = getStoredSession();
  if (!current) return null;
  if (Date.now() < current.expiresAt) {
    return current.idToken;
  }
  if (DEV_AUTH || !current.refreshToken || !COGNITO_DOMAIN || !COGNITO_CLIENT_ID) {
    clearSession();
    return null;
  }

  try {
    const body = new URLSearchParams({
      grant_type: "refresh_token",
      client_id: COGNITO_CLIENT_ID,
      refresh_token: current.refreshToken,
    });

    const resp = await fetch(`${COGNITO_DOMAIN}/oauth2/token`, {
      method: "POST",
      headers: {
        "Content-Type": "application/x-www-form-urlencoded",
      },
      body: body.toString(),
    });

    if (!resp.ok) {
      clearSession();
      return null;
    }

    const data = (await resp.json()) as Record<string, unknown>;
    const updated: AuthSession = {
      ...current,
      idToken: String(data.id_token || current.idToken),
      accessToken: String(data.access_token || current.accessToken),
      expiresAt: Date.now() + (Number(data.expires_in || 3600) - 60) * 1000,
    };
    saveSession(updated);
    return updated.idToken;
  } catch {
    return null;
  }
}

export function signOutAndRedirect(): void {
  clearSession();
  clearPkceState();

  if (typeof window === "undefined") return;
  if (!DEV_AUTH && COGNITO_DOMAIN && COGNITO_CLIENT_ID) {
    const params = new URLSearchParams({
      client_id: COGNITO_CLIENT_ID,
      logout_uri: `${window.location.origin}/`,
    });
    window.location.assign(hostedUiUrl("/logout", params));
  }
}
