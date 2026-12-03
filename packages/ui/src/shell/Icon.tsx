import type { MaterialSymbol } from "material-symbols";
import type { ReactElement } from "react";
import { cx } from "../components/cx";

/** A Material Symbols ligature name, checked at compile time against the pinned font package. */
export type IconName = MaterialSymbol;

export interface IconProps {
  readonly name: IconName;
  /**
   * Filled style (FILL 1, wght 500) for the active nav item or a primary status.
   * Default outlined (FILL 0, wght 400, GRAD 0, opsz 24).
   */
  readonly filled?: boolean;
  readonly className?: string;
}

/**
 * Decorative icon from the self-hosted Material Symbols Outlined variable font.
 * Always `aria-hidden`: put a visible text label (or an accessible name on the control) next to it.
 * `translate="no"` stops page translation from rewriting the ligature text.
 */
export function Icon({ name, filled = false, className }: IconProps): ReactElement {
  return (
    <span className={cx("zogo-icon", className)} data-filled={filled ? "true" : undefined} aria-hidden="true" translate="no">
      {name}
    </span>
  );
}
