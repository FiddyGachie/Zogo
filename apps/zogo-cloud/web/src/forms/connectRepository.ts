/**
 * Logic of the connect-repository form: the texts it must show, the response parser and the
 * `useConnectRepository` hook. The component only renders what this hook returns. Typed values
 * are never logged, stored or echoed; a value that looks like a token is cleared and not sent.
 */
import { useApiClient } from "@zogo/ui";
import { useCallback, useMemo, useRef, useState, type FormEvent } from "react";
import {
  enabledProviders,
  type Capabilities,
  type ProviderCapability,
} from "./capabilities";
import { mapFormFailure } from "./errors";
import { buildConnectRepositoryRequest } from "./requests";
import {
  validateCredentialRef,
  validateFullName,
  validateProviderInstance,
  type ProviderId,
} from "./validators";

/** Shown when a token was typed where the variable name belongs (Requirement 28.2). */
export const TOKEN_CLEARED_MESSAGE =
  "Enter the name of the server variable, not the token itself";

/** Permanent notice for `local_checkout` (Requirement 30.13). */
export const LOCAL_NOTICE =
  "LOCAL working copy: development only. Environment files and generated folders are not read.";

export const ATTESTATION_HELP =
  "Required when the provider cannot report the token's scopes. ZOGO cannot verify this claim: it records that you stated the credential is read-only, and every assessment of the repository says so.";

export const PROVIDERS_UNAVAILABLE = "Providers unavailable";

/** Example repository for the "Use the example repository" button. It carries no credential. */
export const EXAMPLE_REPOSITORY = {
  providerId: "github",
  fullName: "FiddyGachie/Zogo",
} as const;

/** Example name of the server variable; shown as a hint only and never filled in. */
export const EXAMPLE_CREDENTIAL_REF_NAME = "ZOGO_CLOUD_GITHUB_TOKEN_ZOGO";

export const PROVIDER_LABELS: Readonly<Record<ProviderId, string>> = {
  github: "GitHub",
  gitlab: "GitLab",
  local_fixture: "Local fixture",
  local_checkout: "Local checkout",
};

export const CONNECT_FIELDS: readonly string[] = [
  "provider_id",
  "provider_instance",
  "full_name",
  "credential_ref",
  "read_only_attestation",
];

export interface ConnectResult {
  readonly repositoryId: string;
  readonly fullName: string;
  /** `credential_check.result` as the API returned it. */
  readonly checkResult: string;
}

type Rec = Readonly<Record<string, unknown>>;

function asRecord(value: unknown): Rec {
  if (typeof value !== "object" || value === null || Array.isArray(value))
    throw new Error("shape");
  return value as Rec;
}

function asString(value: unknown): string {
  if (typeof value !== "string" || value === "")
    throw new Error("shape:string");
  return value;
}

export function parseConnectResult(payload: unknown): ConnectResult {
  const record = asRecord(payload);
  return {
    repositoryId: asString(record["repository_id"]),
    fullName: asString(record["full_name"]),
    checkResult: asString(asRecord(record["credential_check"])["result"]),
  };
}

export interface CredentialCheckText {
  readonly label: string;
  /** Present only for an attested check. */
  readonly limitation: string | null;
}

export function describeCredentialCheck(result: string): CredentialCheckText {
  switch (result) {
    case "read_only_verified":
      return { label: "Read-only verified", limitation: null };
    case "scope_undetectable_attested":
      return {
        label: "Scope not detectable, attested by you",
        limitation:
          "Limitation: ZOGO cannot verify that the credential is read-only. Every assessment of this repository states that its scope was not verified.",
      };
    case "not_applicable_local":
      return { label: "Local working copy, no credential", limitation: null };
    default:
      return { label: result.replace(/_/g, " "), limitation: null };
  }
}

export interface ConnectValues {
  readonly providerId: ProviderId | "";
  readonly instance: string;
  readonly fullName: string;
  readonly credentialRef: string;
  readonly attested: boolean;
}

export interface ConnectSummary {
  readonly message: string;
  readonly correlationId?: string | undefined;
  readonly code?: string | undefined;
  /** Offending scope names of `credential_write_scope_detected`. */
  readonly scopes: readonly string[];
}

export type ConnectStatus = "idle" | "pending" | "success" | "error";
export type FieldErrors = Readonly<Record<string, string>>;

export interface ConnectForm {
  readonly values: ConnectValues;
  readonly providers: readonly ProviderCapability[];
  readonly unavailable: readonly ProviderCapability[];
  /** Selected provider after applying the defaults. */
  readonly provider: ProviderCapability | null;
  readonly instances: readonly string[];
  readonly instance: string;
  readonly isLocal: boolean;
  readonly status: ConnectStatus;
  readonly errors: FieldErrors;
  readonly summary: ConnectSummary | null;
  readonly result: ConnectResult | null;
  /** Increments whenever the error summary should take focus. */
  readonly focusSignal: number;
  readonly setProvider: (value: ProviderId) => void;
  readonly setInstance: (value: string) => void;
  readonly setFullName: (value: string) => void;
  readonly setCredentialRef: (value: string) => void;
  readonly setAttested: (value: boolean) => void;
  readonly submit: (event?: FormEvent) => Promise<void>;
  /** True when GitHub is an enabled provider, so the example repository can be offered. */
  readonly canUseExample: boolean;
  /** Fills provider and repository name only. Sends nothing and leaves the credential field alone. */
  readonly useExample: () => void;
}

const EMPTY: FieldErrors = {};

export function useConnectRepository(
  capabilities: Capabilities,
  onConnected?: () => void,
): ConnectForm {
  const client = useApiClient();
  const [values, setValues] = useState<ConnectValues>({
    providerId: "",
    instance: "",
    fullName: "",
    credentialRef: "",
    attested: false,
  });
  const [status, setStatus] = useState<ConnectStatus>("idle");
  const [errors, setErrors] = useState<FieldErrors>(EMPTY);
  const [summary, setSummary] = useState<ConnectSummary | null>(null);
  const [result, setResult] = useState<ConnectResult | null>(null);
  const [focusSignal, setFocusSignal] = useState(0);
  const pending = useRef(false);

  const providers = useMemo(
    () => enabledProviders(capabilities),
    [capabilities],
  );
  const unavailable = useMemo(
    () => capabilities.providers.filter((item) => !item.enabled),
    [capabilities],
  );
  const provider =
    providers.find((item) => item.provider_id === values.providerId) ??
    providers[0] ??
    null;
  const instances = useMemo(
    () =>
      provider?.provider_id === "gitlab"
        ? provider.instances.map((item) => item.label)
        : [],
    [provider],
  );
  const instance = instances.includes(values.instance)
    ? values.instance
    : (instances[0] ?? "");
  const isLocal = provider?.provider_id === "local_checkout";

  const clearError = useCallback((field: string) => {
    setErrors((current) => {
      if (current[field] === undefined) return current;
      const { [field]: _removed, ...rest } = current;
      return rest;
    });
  }, []);

  const change = useCallback(
    (patch: Partial<ConnectValues>, field: string) => {
      setValues((current) => ({ ...current, ...patch }));
      clearError(field);
    },
    [clearError],
  );

  const fail = useCallback((next: FieldErrors, message: string) => {
    setErrors(next);
    setSummary({ message, scopes: [] });
    setStatus("error");
    setFocusSignal((value) => value + 1);
  }, []);

  const submit = useCallback(
    async (event?: FormEvent): Promise<void> => {
      event?.preventDefault();
      if (pending.current || provider === null) return;
      const providerId = provider.provider_id;
      const local = providerId === "local_checkout";
      const fullName = values.fullName.trim();
      const found: Record<string, string> = {};
      const nameIssue = validateFullName(providerId, fullName);
      if (nameIssue !== null) found["full_name"] = nameIssue.message;
      if (!local) {
        const refIssue = validateCredentialRef(values.credentialRef);
        if (refIssue !== null) {
          found["credential_ref"] = refIssue.clearField
            ? TOKEN_CLEARED_MESSAGE
            : refIssue.message;
          if (refIssue.clearField)
            setValues((current) => ({ ...current, credentialRef: "" }));
        }
      }
      if (
        providerId === "gitlab" &&
        instances.length > 0 &&
        validateProviderInstance(instance, instances) !== null
      ) {
        found["provider_instance"] = "Choose one of the listed instances.";
      }
      if (Object.keys(found).length > 0) {
        fail(
          found,
          found["credential_ref"] === TOKEN_CLEARED_MESSAGE
            ? "Nothing was sent."
            : "Check the fields marked below. Nothing was sent.",
        );
        return;
      }

      const request = buildConnectRepositoryRequest({
        providerId,
        fullName,
        providerInstance: providerId === "gitlab" ? instance : undefined,
        credentialRef: local ? undefined : values.credentialRef,
        readOnlyAttestation: local ? undefined : values.attested,
      });
      // Connect carries no Idempotency-Key (Requirement 28.10 names the assessment only), so a
      // retry resubmits the same body; any header the builder adds is passed through unchanged.
      pending.current = true;
      setStatus("pending");
      setErrors(EMPTY);
      setSummary(null);
      setResult(null);
      try {
        const connected = await client.request(request.path, {
          method: request.method,
          body: request.body,
          headers: request.headers,
          parse: parseConnectResult,
        });
        setResult(connected);
        setStatus("success");
        setValues((current) => ({
          ...current,
          fullName: "",
          credentialRef: "",
          attested: false,
        }));
        onConnected?.();
      } catch (error) {
        const failure = mapFormFailure(error, CONNECT_FIELDS);
        const next: Record<string, string> = { ...failure.fields };
        if (failure.code === "secret_in_request_rejected") {
          setValues((current) => ({ ...current, credentialRef: "" }));
          next["credential_ref"] = TOKEN_CLEARED_MESSAGE;
        }
        setErrors(next);
        setSummary({
          message: failure.message,
          correlationId: failure.correlationId,
          code: failure.code,
          scopes: failure.scopes,
        });
        setStatus("error");
        setFocusSignal((value) => value + 1);
      } finally {
        pending.current = false;
      }
    },
    [client, fail, instance, instances, onConnected, provider, values],
  );

  return {
    values,
    providers,
    unavailable,
    provider,
    instances,
    instance,
    isLocal,
    status,
    errors,
    summary,
    result,
    focusSignal,
    setProvider: (value) => change({ providerId: value }, "provider_id"),
    setInstance: (value) => change({ instance: value }, "provider_instance"),
    setFullName: (value) => change({ fullName: value }, "full_name"),
    setCredentialRef: (value) =>
      change({ credentialRef: value }, "credential_ref"),
    setAttested: (value) =>
      change({ attested: value }, "read_only_attestation"),
    submit,
    canUseExample: providers.some(
      (item) => item.provider_id === EXAMPLE_REPOSITORY.providerId,
    ),
    useExample: () => {
      setValues((current) => ({
        ...current,
        providerId: EXAMPLE_REPOSITORY.providerId,
        fullName: EXAMPLE_REPOSITORY.fullName,
      }));
      clearError("provider_id");
      clearError("full_name");
    },
  };
}
