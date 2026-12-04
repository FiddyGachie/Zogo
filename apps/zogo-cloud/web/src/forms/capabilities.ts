/**
 * `GET /api/v1/cloud/capabilities`: validated shape and the `useCapabilities` hook.
 * The response carries no credential names; it only says what the forms may offer.
 */
import { ApiError, useApiClient, type AsyncState } from "@zogo/ui";
import { useCallback, useEffect, useState } from "react";
import { PROVIDER_IDS, type ProviderId } from "./validators";

export interface GitlabInstance {
  readonly label: string;
  readonly host: string | null;
}

export interface ProviderCapability {
  readonly provider_id: ProviderId;
  readonly enabled: boolean;
  readonly reason: string | null;
  readonly instances: readonly GitlabInstance[];
}

export interface Capabilities {
  readonly providers: readonly ProviderCapability[];
  readonly scan_formats: readonly string[];
  readonly max_scan_bytes: number;
  readonly forecast_horizon_days_options: readonly number[];
  readonly remediation_types_by_provider: Readonly<Record<string, readonly string[]>>;
}

type Rec = Readonly<Record<string, unknown>>;

function rec(value: unknown): Rec {
  if (typeof value !== "object" || value === null || Array.isArray(value)) throw new Error("shape");
  return value as Rec;
}
function arr(value: unknown): readonly unknown[] {
  if (!Array.isArray(value)) throw new Error("shape:list");
  return value;
}
function strOf(value: unknown): string {
  if (typeof value !== "string") throw new Error("shape:string");
  return value;
}
function isProviderId(value: string): value is ProviderId {
  return (PROVIDER_IDS as readonly string[]).includes(value);
}

function parseProvider(value: unknown): ProviderCapability {
  const r = rec(value);
  const id = strOf(r["provider_id"]);
  if (!isProviderId(id)) throw new Error("shape:provider_id");
  if (typeof r["enabled"] !== "boolean") throw new Error("shape:enabled");
  const reason = r["reason"];
  if (reason !== null && reason !== undefined && typeof reason !== "string") throw new Error("shape:reason");
  const instances =
    r["instances"] === undefined
      ? []
      : arr(r["instances"]).map((item): GitlabInstance => {
          const inst = rec(item);
          const host = inst["host"];
          if (host !== null && host !== undefined && typeof host !== "string") throw new Error("shape:host");
          return { label: strOf(inst["label"]), host: host ?? null };
        });
  return { provider_id: id, enabled: r["enabled"], reason: reason ?? null, instances };
}

export function parseCapabilities(payload: unknown): Capabilities {
  const r = rec(payload);
  const max = r["max_scan_bytes"];
  if (typeof max !== "number" || !Number.isInteger(max) || max <= 0) throw new Error("shape:max_scan_bytes");
  const horizons = arr(r["forecast_horizon_days_options"]).map((item) => {
    if (typeof item !== "number" || !Number.isInteger(item) || item <= 0) throw new Error("shape:horizon");
    return item;
  });
  const remediation: Record<string, readonly string[]> = {};
  for (const [key, value] of Object.entries(rec(r["remediation_types_by_provider"]))) {
    remediation[key] = arr(value).map(strOf);
  }
  return {
    providers: arr(r["providers"]).map(parseProvider),
    scan_formats: arr(r["scan_formats"]).map(strOf),
    max_scan_bytes: max,
    forecast_horizon_days_options: horizons,
    remediation_types_by_provider: remediation,
  };
}

export const CAPABILITIES_PATH = "/cloud/capabilities";

/** Providers the form may offer. */
export function enabledProviders(capabilities: Capabilities): readonly ProviderCapability[] {
  return capabilities.providers.filter((provider) => provider.enabled);
}

export function failureToState(error: unknown): Extract<AsyncState<never>, { status: "error" }> {
  if (error instanceof ApiError) {
    const body = error.error;
    return {
      status: "error",
      message: body?.message ?? "The request failed.",
      code: body?.code ?? `http_${error.status}`,
      ...(body !== null ? { correlationId: body.correlation_id } : {}),
    };
  }
  return { status: "error", message: "The request failed.", code: "request_failed" };
}

export interface CapabilitiesResource {
  readonly state: AsyncState<Capabilities>;
  readonly retry: () => void;
}

/**
 * Loads the capabilities once per mount. `empty` means the server answered but no provider is
 * enabled. `enabled` false keeps the hook idle in `loading` (for example in sample mode).
 */
export function useCapabilities(enabled = true): CapabilitiesResource {
  const client = useApiClient();
  const [state, setState] = useState<AsyncState<Capabilities>>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((value) => value + 1), []);

  useEffect(() => {
    if (!enabled) return;
    let cancelled = false;
    setState({ status: "loading" });
    client.request(CAPABILITIES_PATH, { parse: parseCapabilities }).then(
      (data) => {
        if (cancelled) return;
        setState(enabledProviders(data).length === 0 ? { status: "empty" } : { status: "success", data });
      },
      (error: unknown) => {
        if (!cancelled) setState(failureToState(error));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [client, enabled, attempt]);

  return { state, retry };
}
