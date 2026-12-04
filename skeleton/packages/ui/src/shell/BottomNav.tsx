import { useEffect, useRef, useState, type ReactElement } from "react";
import { Link, useLocation } from "../router";
import { Icon } from "./Icon";
import { isNavCurrent, splitMobileNav, type ShellNavigation } from "./navigation";
import { NavCount } from "./SideRail";
import { Sheet } from "./Sheet";

export interface BottomNavProps {
  readonly navigation: ShellNavigation;
}

/**
 * Mobile bottom bar (<768px): up to three primary sections plus "More", which opens a sheet
 * with the remaining sections. "More" is marked current when the active page lives in it.
 */
export function BottomNav({ navigation }: BottomNavProps): ReactElement {
  const { pathname } = useLocation();
  const { primary, more } = splitMobileNav(navigation.items);
  const [open, setOpen] = useState(false);
  const moreButton = useRef<HTMLButtonElement>(null);
  const moreCurrent = more.some((item) => isNavCurrent(item.to, pathname));

  // Close the sheet after navigation (a link inside it was followed).
  useEffect(() => {
    setOpen(false);
  }, [pathname]);

  return (
    <nav className="zogo-bottom-nav zogo-glass" aria-label={`${navigation.label} (compact)`}>
      <ul className="zogo-bottom-nav__list">
        {primary.map((item) => {
          const current = isNavCurrent(item.to, pathname);
          return (
            <li key={item.to}>
              <Link to={item.to} className="zogo-bottom-nav__link" aria-current={current ? "page" : undefined}>
                <Icon name={item.icon} filled={current} />
                <span>{item.shortLabel ?? item.label}</span>
                <NavCount count={item.count} />
              </Link>
            </li>
          );
        })}
        {more.length > 0 ? (
          <li>
            <button
              ref={moreButton}
              type="button"
              className="zogo-bottom-nav__link"
              aria-haspopup="dialog"
              aria-expanded={open}
              data-current={moreCurrent ? "true" : undefined}
              onClick={() => setOpen(true)}
            >
              <Icon name="more_horiz" filled={moreCurrent} />
              <span>More</span>
            </button>
          </li>
        ) : null}
      </ul>
      <Sheet open={open} title="More sections" onClose={() => setOpen(false)} returnFocusRef={moreButton}>
        <ul className="zogo-menu__list">
          {more.map((item) => {
            const current = isNavCurrent(item.to, pathname);
            return (
              <li key={item.to}>
                <Link to={item.to} className="zogo-menu__link zogo-sheet__link" aria-current={current ? "page" : undefined}>
                  <Icon name={item.icon} filled={current} />
                  <span>{item.label}</span>
                  <NavCount count={item.count} />
                </Link>
              </li>
            );
          })}
        </ul>
      </Sheet>
    </nav>
  );
}
