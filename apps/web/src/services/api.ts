export async function fetchJson<T>(path: string): Promise<T> {
  const response = await fetch(path);
  if (!response.ok) {
    let detail = `Request failed (${response.status})`;
    try {
      const body: unknown = await response.json();
      if (isDetail(body)) {
        detail = body.detail;
      }
    } catch {
      // The body was not JSON; keep the status-based message.
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

function isDetail(value: unknown): value is { detail: string } {
  return (
    typeof value === "object" &&
    value !== null &&
    "detail" in value &&
    typeof value.detail === "string"
  );
}
