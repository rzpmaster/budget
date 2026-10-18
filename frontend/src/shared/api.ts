export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}

export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v1${path}`, { ...options, credentials: "same-origin", cache: "no-store", headers: { "Content-Type": "application/json", ...options?.headers } });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    const message = typeof detail === "string" ? detail : Array.isArray(detail) ? detail.map((entry: { msg: string }) => entry.msg).join("; ") : `requestFailed:${response.status}`;
    if (response.status === 401) window.dispatchEvent(new Event("budget:unauthorized"));
    throw new ApiError(message, response.status);
  }
  return response.status === 204 ? undefined as T : response.json();
}

export const write = <T>(path: string, method: string, data?: unknown) => api<T>(path, { method, body: data === undefined ? undefined : JSON.stringify(data) });
