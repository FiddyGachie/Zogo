import { useState, type ReactElement, type ReactNode } from "react";
import { BottomNav } from "../shell/BottomNav";
import type { ShellNavigation } from "../shell/navigation";
import { SideRail } from "../shell/SideRail";
import type { ZogoAppId } from "./cx";

export const MAIN_ID = "zogo-main";

export interface AppShellProps {
  /** Selects the accent palette through `data-app`. */
  readonly appId: ZogoAppId | string;
  /** Brand text shown in the header. */
  readonly brand: string;
  /** Header slots, rendered in order: header actions, app switcher, tenant switcher, user menu. */
  readonly appSwitcher?: ReactNode;
  readonly tenantSwitcher?: ReactNode;
  readonly userMenu?: ReactNode;
  /** Extra top-bar controls placed before the menus (e.g. the sample-workspace toggle). */
  readonly headerActions?: ReactNode;
  /** Replaces the header controls below 768px when `navigation` is set (workspace/account sheet). */
  readonly mobileAccount?: ReactNode;
  /**
   * Section navigation. When set, the shell renders the adaptive layout: a 248px collapsible glass
   * rail at >=1280px, a 72px icon rail at 768-1279px, and a bottom bar with "More" below 768px.
   */
  readonly navigation?: ShellNavigation;
  /** Rendered first inside `<main>` (e.g. the sample-workspace banner). */
  readonly banner?: ReactNode;
  /** aria-live region (toasts). */
  readonly status?: ReactNode;
  readonly footer?: ReactNode;
  readonly children: ReactNode;
}

/** Maps app ids such as `status_desk` to the CSS palette key. */
export function themeKey(appId: string): string {
  return appId.trim().toLowerCase().replace(/_/g, "-");
}

/**
 * Page chrome. This is the only component that renders `<main>`; views placed in
 * `children` must use `section`/`article`/`div`, never a second `main`.
 */
export function AppShell(props: AppShellProps): ReactElement {
  const { appId, brand, appSwitcher, tenantSwitcher, userMenu, headerActions, mobileAccount, navigation, banner, status, footer, children } =
    props;
  const [railCollapsed, setRailCollapsed] = useState(false);
  const withNav = navigation !== undefined && navigation.items.length > 0;
  return (
    <div
      className="zogo-root"
      data-app={themeKey(appId)}
      data-layout={withNav ? "rail" : "stack"}
      data-rail={withNav ? (railCollapsed ? "collapsed" : "expanded") : undefined}
    >
      <a className="zogo-skip-link" href={`#${MAIN_ID}`}>
        Skip to main content
      </a>
      <header className="zogo-header zogo-glass">
        <span className="zogo-brand">{brand}</span>
        <div className="zogo-header__controls">
          {headerActions}
          {appSwitcher}
          {tenantSwitcher}
          {userMenu}
        </div>
        {withNav && mobileAccount !== undefined ? <div className="zogo-header__mobile">{mobileAccount}</div> : null}
      </header>
      {withNav ? <SideRail navigation={navigation} collapsed={railCollapsed} onToggleCollapsed={() => setRailCollapsed((value) => !value)} /> : null}
      <main className="zogo-main" id={MAIN_ID} tabIndex={-1}>
        {banner}
        {children}
      </main>
      {footer !== undefined ? <footer className="zogo-footer">{footer}</footer> : null}
      {withNav ? <BottomNav navigation={navigation} /> : null}
      {status}
    </div>
  );
}
