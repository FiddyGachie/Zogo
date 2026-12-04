import { useState, type FormEvent, type ReactElement } from "react";
import { DisclosureMenu } from "../components/DisclosureMenu";
import { Input } from "../components/Field";
import { Badge, Button } from "../components/Primitives";
import { GlassCard } from "../components/Layout";
import { InlineNotice } from "../components/States";
import type { TenantIssue } from "./session";

export interface TenantOption {
  readonly id: string;
  readonly name: string;
  readonly role?: string | undefined;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Pure: a tenant id typed by the user must look like a UUID. Returns an error message or null. */
export function validateTenantId(value: string): string | null {
  return UUID.test(value.trim()) ? null : "Enter the tenant ID in UUID format.";
}

export interface TenantPickerProps {
  readonly tenants: readonly TenantOption[];
  readonly currentTenantId: string | undefined;
  readonly onSelect: (tenantId: string) => void;
}

/**
 * Lists known tenants as buttons. When none are known (the API's `/me` does not return
 * memberships yet) the user types a tenant ID. The choice is only ever sent as `X-Zogo-Tenant`
 * and the server re-checks membership.
 */
export function TenantPicker({ tenants, currentTenantId, onSelect }: TenantPickerProps): ReactElement {
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  function submit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    const problem = validateTenantId(value);
    if (problem !== null) {
      setError(problem);
      return;
    }
    setError(null);
    onSelect(value.trim());
  }

  return (
    <>
      {tenants.length > 0 ? (
        <ul className="zogo-menu__list" aria-label="Your tenants">
          {tenants.map((tenant) => (
            <li key={tenant.id}>
              <Button
                variant={tenant.id === currentTenantId ? "primary" : "secondary"}
                aria-pressed={tenant.id === currentTenantId}
                onClick={() => onSelect(tenant.id)}
              >
                {tenant.name}
                {tenant.role !== undefined ? ` (${tenant.role})` : ""}
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <form onSubmit={submit} noValidate>
          <Input
            label="Tenant ID"
            hint="Ask your administrator for the tenant ID."
            error={error ?? undefined}
            value={value}
            onChange={(event) => setValue(event.target.value)}
            autoComplete="off"
            spellCheck={false}
          />
          <Button type="submit">Use this tenant</Button>
        </form>
      )}
    </>
  );
}

export interface TenantSwitcherProps {
  readonly tenants: readonly TenantOption[];
  readonly currentTenantId: string | undefined;
  readonly currentTenantName: string | undefined;
  readonly onSelect: (tenantId: string) => void;
}

/** Header control. Closes and returns focus to its trigger after a selection. */
export function TenantSwitcher(props: TenantSwitcherProps): ReactElement {
  const { tenants, currentTenantId, currentTenantName, onSelect } = props;
  return (
    <DisclosureMenu label={`Tenant: ${currentTenantName ?? "not selected"}`} panelLabel="Switch tenant" align="end">
      {(close) => (
        <TenantPicker
          tenants={tenants}
          currentTenantId={currentTenantId}
          onSelect={(id) => {
            onSelect(id);
            close();
          }}
        />
      )}
    </DisclosureMenu>
  );
}

/** Inline prompt shown in the page when the API asks for, or rejects, the tenant. */
export function TenantPrompt({
  issue,
  tenants,
  currentTenantId,
  onSelect,
}: TenantPickerProps & { readonly issue: TenantIssue }): ReactElement {
  const title = issue.kind === "not_permitted" ? "You cannot use that tenant" : "Choose a tenant";
  return (
    <GlassCard
      as="section"
      title={title}
      tone={issue.kind === "not_permitted" ? "danger" : "warning"}
      actions={<Badge tone={issue.kind === "not_permitted" ? "danger" : "warning"}>Tenant required</Badge>}
    >
      <InlineNotice tone={issue.kind === "not_permitted" ? "danger" : "warning"}>
        {issue.message}
        {issue.correlationId !== undefined ? ` (Correlation ID: ${issue.correlationId})` : ""}
      </InlineNotice>
      <TenantPicker tenants={tenants} currentTenantId={currentTenantId} onSelect={onSelect} />
    </GlassCard>
  );
}
