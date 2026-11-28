const base = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");

export async function request(path, { body, ...options } = {}) {
  const response = await fetch(`${base}/api${path}`, {
    ...options, headers: { Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) },
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  const data = await response.json().catch(() => null);
  if (!response.ok || data === null) {
    const error = new Error(data?.error?.message || `Request failed (HTTP ${response.status}).`);
    error.status = response.status;
    error.type = data?.error?.type;
    throw error;
  }
  return data;
}

export const post = (path, body = {}) => request(path, { method: "POST", body });
export const getRun = (id, options) => request(`/runs/${encodeURIComponent(id)}`, options);
