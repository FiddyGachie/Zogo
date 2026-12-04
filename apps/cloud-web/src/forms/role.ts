/**
 * The caller's Role comes from `GET /me`, never from a client-held value. Hiding a form is a
 * convenience; the server checks the Role again on every request.
 */
import { useApiClient } from "@zogo/ui";
import { useEffect, useState } from "react";

export type RoleState =
  | { readonly status: "loading" }
  | { readonly status: "unknown" }
  | { readonly status: "known"; readonly role: string };

const CONNECT_ROLES: readonly string[] = ["admin", "owner"];

/** Roles that may connect a repository (Requirement 28.12). Anything else, including unknown, may not. */
export function canConnectRepository(role: string): boolean {
  return CONNECT_ROLES.includes(role);
}

function parseRole(payload: unknown): string {
  if (typeof payload !== "object" || payload === null) throw new Error("shape");
  const role = (payload as Record<string, unknown>)["role"];
  if (typeof role !== "string" || role === "") throw new Error("shape:role");
  return role;
}

const WRITE_ROLES: readonly string[] = ["member", "admin", "owner"];

/** Roles that may import a scan file and start an assessment (Requirements 22.13, 28.12). */
export function canImportAndAssess(role: string): boolean {
  return WRITE_ROLES.includes(role);
}

export function useRole(): RoleState {
  const client = useApiClient();
  const [state, setState] = useState<RoleState>({ status: "loading" });
  useEffect(() => {
    let cancelled = false;
    setState({ status: "loading" });
    client.request("/me", { parse: parseRole }).then(
      (role) => {
        if (!cancelled) setState({ status: "known", role });
      },
      () => {
        if (!cancelled) setState({ status: "unknown" });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [client]);
  return state;
}
