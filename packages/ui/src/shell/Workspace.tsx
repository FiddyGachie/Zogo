import { useRef, useState, type FormEvent, type ReactElement, type ReactNode } from "react";
import { validateTenantId, type TenantOption } from "../auth/Tenant";
import { DisclosureMenu } from "../components/DisclosureMenu";
import { Input } from "../components/Field";
import { Button } from "../components/Primitives";
import { Icon } from "./Icon";
import { Sheet } from "./Sheet";

export interface WorkspacePickerProps {
  /** Memberships reported by `/me` only. Never client-side seed data. */
  readonly memberships: readonly TenantOption[];
  readonly currentTenantId: string | undefined;
  /** The ID goes only into the `X-Zogo-Tenant` header; the server re-checks membership. */
  readonly onSelect: (tenantId: string) => void;
}

/**
 * Lists the memberships `/me` returned and offers a typed workspace ID (UUID-validated) for
 * other workspaces. Choosing one never grants access: the server decides on the next request.
 */
export function WorkspacePicker({ memberships, currentTenantId, onSelect }: WorkspacePickerProps): ReactElement {
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | undefined>(undefined);
  function submit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    const problem = validateTenantId(value);
    if (problem !== null) {
      setError(problem);
      return;
    }
    setError(undefined);
    onSelect(value.trim().toLowerCase());
  }
  return (
    <div className="zogo-workspace-picker">
      {memberships.length > 0 ? (
        <ul className="zogo-menu__list" aria-label="Your workspaces">
          {memberships.map((tenant) => {
            const current = tenant.id === currentTenantId;
            return (
              <li key={tenant.id}>
                <button
                  type="button"
                  className="zogo-menu__link zogo-workspace-picker__option"
                  aria-pressed={current}
                  onClick={() => onSelect(tenant.id)}
                >
                  <Icon name="apartment" filled={current} />
                  <span>
                    {tenant.name}
                    {tenant.role !== undefined ? ` (${tenant.role})` : ""}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="zogo-field__hint">No workspace has been confirmed by the server yet.</p>
      )}
      <form onSubmit={submit} noValidate className="zogo-workspace-picker__form">
        <Input
          label="Workspace ID"
          hint="Open another workspace you belong to. The server checks your membership."
          error={error}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          autoComplete="off"
          spellCheck={false}
        />
        <Button type="submit" variant="secondary">
          Switch workspace
        </Button>
      </form>
    </div>
  );
}

export interface WorkspaceSwitcherProps extends WorkspacePickerProps {
  readonly currentName: string | undefined;
}

/** Top-bar workspace control. Closes and returns focus to its trigger after a selection. */
export function WorkspaceSwitcher({ currentName, onSelect, ...rest }: WorkspaceSwitcherProps): ReactElement {
  return (
    <DisclosureMenu
      label={
        <>
          <Icon name="apartment" />
          <span>Workspace: {currentName ?? "not selected"}</span>
          <Icon name="keyboard_arrow_down" />
        </>
      }
      panelLabel="Switch workspace"
      align="end"
    >
      {(close) => (
        <WorkspacePicker
          {...rest}
          onSelect={(id) => {
            onSelect(id);
            close();
          }}
        />
      )}
    </DisclosureMenu>
  );
}

export interface AccountDetailsProps {
  readonly name: string;
  readonly role: string | undefined;
  readonly tenantName: string | undefined;
}

export function AccountDetails({ name, role, tenantName }: AccountDetailsProps): ReactElement {
  return (
    <dl className="zogo-account-details">
      <dt>Signed in as</dt>
      <dd>{name}</dd>
      {tenantName !== undefined ? (
        <>
          <dt>Workspace</dt>
          <dd>{tenantName}</dd>
        </>
      ) : null}
      {role !== undefined ? (
        <>
          <dt>Role</dt>
          <dd>{role}</dd>
        </>
      ) : null}
    </dl>
  );
}

export interface MobileAccountSheetProps extends WorkspacePickerProps, AccountDetailsProps {
  readonly onSignOut: () => void;
  /** Extra controls for small screens, e.g. the sample toggle. */
  readonly extra?: ReactNode;
}

/** Compact header (<768px): one button opens a sheet with workspace, account and extra controls. */
export function MobileAccountSheet({ name, role, tenantName, onSignOut, extra, onSelect, ...picker }: MobileAccountSheetProps): ReactElement {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  return (
    <>
      <button
        ref={trigger}
        type="button"
        className="zogo-button zogo-icon-button zogo-mobile-account"
        data-variant="secondary"
        aria-label="Workspace and account"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen(true)}
      >
        <Icon name="account_circle" />
      </button>
      <Sheet open={open} title="Workspace and account" onClose={() => setOpen(false)} returnFocusRef={trigger}>
        <AccountDetails name={name} role={role} tenantName={tenantName} />
        {extra}
        <WorkspacePicker
          {...picker}
          onSelect={(id) => {
            onSelect(id);
            setOpen(false);
          }}
        />
        <Button variant="secondary" onClick={onSignOut}>
          <Icon name="logout" />
          Sign out
        </Button>
      </Sheet>
    </>
  );
}
