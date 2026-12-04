import type { ReactElement, ReactNode } from "react";
import type { ButtonVariant } from "../components/Primitives";
import { cx } from "../components/cx";
import { Link } from "../router";
import { Icon, type IconName } from "./Icon";

export interface ActionLinkProps {
  readonly to: string;
  readonly children: ReactNode;
  /** Default `ghost`. */
  readonly variant?: ButtonVariant;
  /** Leading icon (decorative). */
  readonly icon?: IconName;
  /** Show a trailing arrow as a directional cue. Default true. */
  readonly arrow?: boolean;
  readonly size?: "md" | "sm";
  readonly className?: string;
}

/**
 * Navigation that looks like a ghost/secondary button ("Open risk report →"). It is still an
 * `<a href>`, so it behaves as a link for keyboard, middle-click and screen readers.
 */
export function ActionLink({ to, children, variant = "ghost", icon, arrow = true, size = "md", className }: ActionLinkProps): ReactElement {
  return (
    <Link to={to} className={cx("zogo-button", "zogo-action-link", className)} data-variant={variant} data-size={size}>
      {icon !== undefined ? <Icon name={icon} /> : null}
      <span>{children}</span>
      {arrow ? <Icon name="arrow_forward" className="zogo-action-link__arrow" /> : null}
    </Link>
  );
}
