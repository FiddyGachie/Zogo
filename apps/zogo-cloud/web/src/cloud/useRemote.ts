import { useApiClient } from "@zogo/ui";
import { useCallback, useEffect, useState } from "react";

export type Remote<T> =
  | { readonly status: "loading" }
  | { readonly status: "error"; readonly error: unknown }
  | { readonly status: "success"; readonly data: T };

export interface RemoteResult<T> {
  readonly state: Remote<T>;
  readonly reload: () => void;
}

/**
 * GET `path` through the shared API client (auth, tenant header and 401 handling live there).
 * `path === null` keeps the hook idle in the loading state until a path is available.
 */
export function useRemote<T>(
  path: string | null,
  parse: (payload: unknown) => T,
): RemoteResult<T> {
  const client = useApiClient();
  const [state, setState] = useState<Remote<T>>({ status: "loading" });
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((value) => value + 1), []);

  useEffect(() => {
    if (path === null) return;
    let cancelled = false;
    setState({ status: "loading" });
    client.request<T>(path, { parse }).then(
      (data) => {
        if (!cancelled) setState({ status: "success", data });
      },
      (error: unknown) => {
        if (!cancelled) setState({ status: "error", error });
      },
    );
    return () => {
      cancelled = true;
    };
    // `parse` is a module-level function in every caller; it is intentionally not a dependency.
  }, [client, path, tick]);

  return { state, reload };
}
