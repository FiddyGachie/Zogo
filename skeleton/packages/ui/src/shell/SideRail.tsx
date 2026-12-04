import { useId, useRef, type KeyboardEvent, type ReactElement } from "react";
import { Link, useLocation } from "../router";
import { Icon } from "./Icon";
import { isNavCurrent, nextNavIndex, type NavItem, type ShellNavigation } from "./navigation";

export function NavCount({ count }: { readonly count: number | undefined }): ReactElement | null {
  if (count === undefined) return null;
  return (
    <span className="zogo-nav-count">
      <span aria-hidden="true">{count}</span>
      <span className="zogo-visually-hidden">, {count} {count === 1 ? "item" : "items"}</span>
    </span>
  );
}

function RailLink({ item, current }: { readonly item: NavItem; readonly current: boolean }): ReactElement {
  return (
    <Link to={item.to} className="zogo-rail__link" aria-current={current ? "page" : undefined} title={item.label}>
      <Icon name={item.icon} filled={current} />
      <span className="zogo-rail__label">{item.label}</span>
      <NavCount count={item.count} />
    </Link>
  );
}

export interface SideRailProps {
  readonly navigation: ShellNavigation;
  /** Desktop only: collapsed shows icons (72px), expanded shows labels (248px). Tablet is always icons. */
  readonly collapsed: boolean;
  readonly onToggleCollapsed: () => void;
}

/**
 * Left glass rail. Every link stays in the Tab order; Arrow Up/Down, Home and End also move
 * focus between links. Labels stay in the accessibility tree when visually collapsed.
 */
export function SideRail({ navigation, collapsed, onToggleCollapsed }: SideRailProps): ReactElement {
  const { pathname } = useLocation();
  const listId = useId();
  const list = useRef<HTMLUListElement>(null);

  function onKeyDown(event: KeyboardEvent<HTMLUListElement>): void {
    const links = Array.from(list.current?.querySelectorAll<HTMLAnchorElement>("a.zogo-rail__link") ?? []);
    const index = links.findIndex((link) => link === document.activeElement);
    if (index < 0) return;
    const next = nextNavIndex(event.key, index, links.length, "vertical");
    if (next === null) return;
    event.preventDefault();
    links[next]?.focus();
  }

  return (
    <nav className="zogo-rail zogo-glass" aria-label={navigation.label} data-collapsed={collapsed ? "true" : "false"}>
      <ul className="zogo-rail__list" id={listId} ref={list} onKeyDown={onKeyDown}>
        {navigation.items.map((item) => (
          <li key={item.to}>
            <RailLink item={item} current={isNavCurrent(item.to, pathname)} />
          </li>
        ))}
      </ul>
      <button
        type="button"
        className="zogo-button zogo-rail__toggle"
        data-variant="ghost"
        aria-expanded={!collapsed}
        aria-controls={listId}
        onClick={onToggleCollapsed}
      >
        <Icon name={collapsed ? "left_panel_open" : "left_panel_close"} />
        <span className="zogo-rail__label">{collapsed ? "Expand navigation" : "Collapse navigation"}</span>
      </button>
    </nav>
  );
}
