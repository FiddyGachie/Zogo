import type { ButtonHTMLAttributes, ReactElement, ReactNode } from "react";
import { cx, type Tone } from "./cx";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";

export interface ButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> {
  readonly variant?: ButtonVariant;
  readonly size?: "md" | "sm";
  /** Shows `loadingLabel` (or children) with aria-busy and disables the button. */
  readonly loading?: boolean;
  readonly loadingLabel?: string;
  readonly children: ReactNode;
}

export function Button({
  variant = "primary",
  size = "md",
  loading = false,
  loadingLabel,
  type = "button",
  className,
  disabled,
  children,
  ...rest
}: ButtonProps): ReactElement {
  return (
    <button
      {...rest}
      type={type}
      className={cx("zogo-button", className)}
      data-variant={variant}
      data-size={size}
      aria-busy={loading || undefined}
      disabled={disabled === true || loading}
    >
      {loading && loadingLabel !== undefined ? loadingLabel : children}
    </button>
  );
}

export interface IconButtonProps
  extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children" | "aria-label"> {
  /** Accessible name. Required: an icon alone is not a name. */
  readonly label: string;
  /** Decorative icon; it is hidden from assistive technology. */
  readonly icon: ReactNode;
  readonly variant?: ButtonVariant;
}

export function IconButton({
  label,
  icon,
  variant = "ghost",
  type = "button",
  className,
  ...rest
}: IconButtonProps): ReactElement {
  return (
    <button
      {...rest}
      type={type}
      aria-label={label}
      title={label}
      className={cx("zogo-button", "zogo-icon-button", className)}
      data-variant={variant}
      data-size="md"
    >
      <span aria-hidden="true">{icon}</span>
    </button>
  );
}

export interface BadgeProps {
  readonly tone?: Tone;
  readonly children: ReactNode;
}

export function Badge({ tone = "neutral", children }: BadgeProps): ReactElement {
  return (
    <span className="zogo-badge" data-tone={tone}>
      {children}
    </span>
  );
}
