const base = process.env.REACT_APP_API_URL || "/api/";

export async function geoApi(command, payload, { signal } = {}) {
  const response = await fetch(`${base}${command}`, {
    method: payload === undefined ? "GET" : "POST",
    credentials: "include",
    signal,
    headers: { "Content-Type": "application/json" },
    body: payload === undefined ? undefined : JSON.stringify(payload),
  });
  const data = await response.json();
  if (!response.ok || data.failed) {
    const error = new Error(data.error || "The request could not be completed");
    error.status = response.status;
    error.details = data.result?.errors || [];
    throw error;
  }
  return data.result;
}
