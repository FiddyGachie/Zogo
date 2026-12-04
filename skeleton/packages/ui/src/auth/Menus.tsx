import { type ReactElement } from "react";
import { DisclosureMenu } from "../components/DisclosureMenu";
import { Button } from "../components/Primitives";
import type { AppLinkTarget } from "../frontendConfig";
import { Icon } from "../shell/Icon";
import { AccountDetails } from "../shell/Workspace";
import { buildHandoffHref } from "./handoff";

export interface AppSwitcherProps {
  readonly links: readonly AppLinkTarget[];
  readonly currentAppId: string;
  /** Seed subject to hand off in local-test mode; null/undefined in oidc mode (IdP session is used). */
  readonly handoffSubject: string | null;
  /** Clock seam for tests. */
  readonly now?: () => number;
}

/** Links to the other ZOGO web apps. Renders nothing when no other app URL is configured. */
export function AppSwitcher({ links, currentAppId, handoffSubject, now = Date.now }: AppSwitcherProps): ReactElement | null {
  if (links.length === 0) return null;
  const hrefFor = (url: string): string => (handoffSubject === null ? url : buildHandoffHref(url, handoffSubject, now()));
  /** Re-stamps the hand-off just before navigation so a link rendered long ago is still fresh. */
  const refresh = (link: AppLinkTarget) => (event: { currentTarget: HTMLAnchorElement }) => {
    event.currentTarget.href = hrefFor(link.url);
  };
  return (
    <DisclosureMenu label="Apps" panelLabel="ZOGO apps">
      <nav aria-label="ZOGO apps">
        <ul className="zogo-menu__list">
          {links.map((link) => {
            const current = link.id === currentAppId;
            return (
              <li key={link.id}>
                <a
                  className="zogo-menu__link"
                  href={current ? link.url : hrefFor(link.url)}
                  {...(current ? { "aria-current": "page" as const } : {})}
                  onClick={current ? undefined : refresh(link)}
                  onAuxClick={current ? undefined : refresh(link)}
                  onFocus={current ? undefined : refresh(link)}
                  onPointerEnter={current ? undefined : refresh(link)}
                >
                  {link.label}
                </a>
              </li>
            );
          })}
        </ul>
      </nav>
    </DisclosureMenu>
  );
}

export interface UserMenuProps {
  readonly name: string;
  readonly role: string | undefined;
  readonly tenantName: string | undefined;
  readonly onSignOut: () => void;
}

export function UserMenu({ name, role, tenantName, onSignOut }: UserMenuProps): ReactElement {
  return (
    <DisclosureMenu
      label={
        <>
          <Icon name="account_circle" />
          <span>Account: {name}</span>
          <Icon name="keyboard_arrow_down" />
        </>
      }
      panelLabel="Account"
      align="end"
    >
      <AccountDetails name={name} role={role} tenantName={tenantName} />
      <Button variant="secondary" onClick={onSignOut}>
        <Icon name="logout" />
        Sign out
      </Button>
    </DisclosureMenu>
  );
}
