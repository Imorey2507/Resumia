import { getLanguage } from "../i18n";
let csrfToken = "";
const pending = new Map<string, string>();
const storagePrefix = "applyforintern-pending-";

export function setCsrfToken(value: string) {
  csrfToken = value;
  if (!value) {
    pending.clear();
    for (const key of Object.keys(sessionStorage)) {
      if (key.startsWith(storagePrefix)) sessionStorage.removeItem(key);
    }
  }
}
export function authHeaders(): Record<string, string> {
  return { "X-CSRF-Token": csrfToken };
}

async function fingerprint(
  version: string,
  path: string,
  method: string,
  body: unknown,
) {
  const input = JSON.stringify([version, path, method, body]);
  const bytes = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(input),
  );
  let output = "";
  for (const value of new Uint8Array(bytes))
    output += value.toString(16).padStart(2, "0");
  return storagePrefix + output;
}

async function request(
  version: string,
  path: string,
  method = "GET",
  body?: unknown,
  key?: string,
) {
  const headers: Record<string, string> = {
    ...authHeaders(),
    "X-UI-Language": getLanguage(),
  };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let operation = "";
  if (method !== "GET") {
    if (version === "v2" && !key) {
      operation = await fingerprint(version, path, method, body);
      key =
        pending.get(operation) ||
        sessionStorage.getItem(operation) ||
        crypto.randomUUID();
      pending.set(operation, key);
      // Only an opaque content hash and request key survive refresh, never answers or profiles.
      sessionStorage.setItem(operation, key);
    }
    headers["Idempotency-Key"] = key || crypto.randomUUID();
  }
  const options = {
    method,
    headers,
    credentials: "same-origin" as RequestCredentials,
    body: body === undefined ? undefined : JSON.stringify(body),
    keepalive: method !== "GET" && path.endsWith("/draft"),
  };
  let response: Response;
  try {
    response = await fetch("/api/" + version + path, options);
  } catch {
    // Read persisted workflow state before resending an uncertain mutation. The
    // original operation key is reused; the server will return its saved receipt.
    if (version === "v2" && method !== "GET") {
      try {
        await fetch("/api/v2/work/status", { credentials: "same-origin" });
      } catch {
        /* Keep the unresolved operation key. */
      }
    }
    response = await fetch("/api/" + version + path, options);
  }
  const result = await response.json();
  if (operation) {
    pending.delete(operation);
    sessionStorage.removeItem(operation);
  }
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith("/auth/"))
      window.dispatchEvent(new Event("session-expired"));
    const detail = result.error?.message || result.detail || "请求失败";
    throw new Error(
      typeof detail === "string" ? detail : JSON.stringify(detail),
    );
  }
  return result.data === undefined ? result : result.data;
}

export function api(
  path: string,
  method = "GET",
  body?: unknown,
  key?: string,
) {
  return request("v1", path, method, body, key);
}
export function v2(path: string, method = "GET", body?: unknown, key?: string) {
  return request("v2", path, method, body, key);
}
