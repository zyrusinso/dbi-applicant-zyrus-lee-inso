import { useEffect, useState } from "react";

// Must match the canonical values the API accepts (backend/pipeline.py).
export const MALLS = ["SM Mall of Asia", "SM Megamall", "SM North EDSA", "SM Southmall"];
export const CATEGORIES = ["Apparel", "Electronics", "Food & Beverage", "Home", "Services"];

export function buildUrl(path, params = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== "" && value != null) query.set(key, value);
  }
  const qs = query.toString();
  return qs ? `${path}?${qs}` : path;
}

// FastAPI errors come back as {detail: "..."} or {detail: [{msg}, ...]}.
async function readError(response) {
  try {
    const body = await response.json();
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return body.detail.map((d) => d.msg).join("; ");
  } catch {
    /* not JSON - fall through */
  }
  return `Request failed (${response.status})`;
}

/**
 * Fetch JSON from `url`, refetching when it changes. A newer request aborts
 * the older one, so a slow response can never overwrite a newer filter's data.
 */
export function useApi(url) {
  const [state, setState] = useState({ data: null, loading: true, error: null });

  useEffect(() => {
    const controller = new AbortController();
    setState((prev) => ({ ...prev, loading: true, error: null }));

    fetch(url, { signal: controller.signal })
      .then(async (response) => {
        if (!response.ok) throw new Error(await readError(response));
        return response.json();
      })
      .then((data) => setState({ data, loading: false, error: null }))
      .catch((error) => {
        if (error.name === "AbortError") return;
        setState({ data: null, loading: false, error: error.message || "Cannot reach the API" });
      });

    return () => controller.abort();
  }, [url]);

  return state;
}
