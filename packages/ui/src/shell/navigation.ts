import type { IconName } from "./Icon";

export interface NavItem {
  /** Same-origin route path, e.g. `/findings`. */
  readonly to: string;
  readonly label: string;
  readonly icon: IconName;
  /** Optional count badge. Rendered with a text equivalent for screen readers. */
  readonly count?: number;
  /** Shown directly in the mobile bottom bar; the rest go into the "More" sheet. Max 3 are used. */
  readonly mobilePrimary?: boolean;
  /** Shorter label for the mobile bottom bar, e.g. "Risk" for "Risk report". */
  readonly shortLabel?: string;
}

export interface ShellNavigation {
  /** Accessible name of the section navigation, e.g. "Cloud sections". */
  readonly label: string;
  readonly items: readonly NavItem[];
}

/** `/` matches only itself; other items match their path and any sub-path. */
export function isNavCurrent(to: string, pathname: string): boolean {
  return to === "/" ? pathname === "/" : pathname === to || pathname.startsWith(`${to}/`);
}

export interface MobileSplit {
  readonly primary: readonly NavItem[];
  readonly more: readonly NavItem[];
}

/** Up to three `mobilePrimary` items go in the bottom bar; everything else goes into "More". */
export function splitMobileNav(items: readonly NavItem[]): MobileSplit {
  const primary = items.filter((item) => item.mobilePrimary === true).slice(0, 3);
  return { primary, more: items.filter((item) => !primary.includes(item)) };
}

/** Next index for roving arrow-key focus in a vertical or horizontal list. Returns null for other keys. */
export function nextNavIndex(key: string, current: number, length: number, orientation: "vertical" | "horizontal"): number | null {
  if (length === 0) return null;
  const forward = orientation === "vertical" ? "ArrowDown" : "ArrowRight";
  const backward = orientation === "vertical" ? "ArrowUp" : "ArrowLeft";
  switch (key) {
    case forward:
      return (current + 1) % length;
    case backward:
      return (current - 1 + length) % length;
    case "Home":
      return 0;
    case "End":
      return length - 1;
    default:
      return null;
  }
}
