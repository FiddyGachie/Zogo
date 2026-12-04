import type { ReactElement } from "react";

/**
 * Original ZOGO brand marks as React components. They mirror the standalone SVG files in this folder.
 * Decorative by default (aria-hidden): callers put the visible name next to the mark. Pass `title`
 * to expose a mark as an image instead. Gradient ids are static; repeated marks reuse identical defs.
 */
export interface MarkProps {
  readonly size?: number;
  readonly title?: string;
  readonly className?: string;
}

function Frame({
  size,
  title,
  className,
  viewBox,
  children,
}: MarkProps & { readonly viewBox: string; readonly children: ReactElement }): ReactElement {
  const a11y =
    title === undefined
      ? ({ "aria-hidden": true, focusable: "false" } as const)
      : ({ role: "img", "aria-label": title } as const);
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox={viewBox}
      width={size ?? 40}
      height={size ?? 40}
      {...(className === undefined ? {} : { className })}
      {...a11y}
    >
      {children}
    </svg>
  );
}

export function ZogoMark(props: MarkProps): ReactElement {
  return (
    <Frame {...props} viewBox="0 0 64 64">
      <>
        <defs>
          <linearGradient id="zogo-mark-g" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#1d4ed8" />
            <stop offset="1" stopColor="#115e59" />
          </linearGradient>
        </defs>
        <rect width="64" height="64" rx="16" fill="url(#zogo-mark-g)" />
        <path
          d="M19 20h26L19 44h26"
          fill="none"
          stroke="#fff"
          strokeWidth="6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="47" cy="19" r="4.5" fill="#fff" />
      </>
    </Frame>
  );
}

export function CloudMark(props: MarkProps): ReactElement {
  return (
    <Frame {...props} viewBox="0 0 48 48">
      <>
        <defs>
          <linearGradient id="cloud-mark-g" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#0369a1" />
            <stop offset="1" stopColor="#4338ca" />
          </linearGradient>
        </defs>
        <rect width="48" height="48" rx="12" fill="url(#cloud-mark-g)" />
        <path
          d="M24 9l13 5v10c0 8-6 13-13 16-7-3-13-8-13-16V14z"
          fill="none"
          stroke="#fff"
          strokeWidth="2.5"
          strokeLinejoin="round"
        />
        <path d="M18.5 28.5h11a3.5 3.5 0 0 0 .4-7 5.5 5.5 0 0 0-10.4 1.5 3 3 0 0 0-1 5.5z" fill="#fff" />
      </>
    </Frame>
  );
}

export function HomeMark(props: MarkProps): ReactElement {
  return (
    <Frame {...props} viewBox="0 0 48 48">
      <>
        <defs>
          <linearGradient id="home-mark-g" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#0f766e" />
            <stop offset="1" stopColor="#047857" />
          </linearGradient>
        </defs>
        <rect width="48" height="48" rx="12" fill="url(#home-mark-g)" />
        <path
          d="M10 23L24 11l14 12M13 21v17h22V21"
          fill="none"
          stroke="#fff"
          strokeWidth="2.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="24" cy="30" r="2.5" fill="#fff" />
        <path
          d="M19.5 26a6.5 6.5 0 0 1 9 0M17 23.5a10 10 0 0 1 14 0"
          fill="none"
          stroke="#fff"
          strokeWidth="2"
          strokeLinecap="round"
          transform="translate(0 2)"
        />
      </>
    </Frame>
  );
}

export function StatusDeskMark(props: MarkProps): ReactElement {
  return (
    <Frame {...props} viewBox="0 0 48 48">
      <>
        <defs>
          <linearGradient id="desk-mark-g" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#b45309" />
            <stop offset="1" stopColor="#6d28d9" />
          </linearGradient>
        </defs>
        <rect width="48" height="48" rx="12" fill="url(#desk-mark-g)" />
        <path
          d="M8 26h8l4-10 6 20 4-10h10"
          fill="none"
          stroke="#fff"
          strokeWidth="2.75"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="40" cy="26" r="2.5" fill="#fff" />
      </>
    </Frame>
  );
}

export function YourAppMark(props: MarkProps): ReactElement {
  return (
    <Frame {...props} viewBox="0 0 48 48">
      <>
        <defs>
          <linearGradient id="your-mark-g" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#475569" />
            <stop offset="1" stopColor="#0f172a" />
          </linearGradient>
        </defs>
        <rect width="48" height="48" rx="12" fill="url(#your-mark-g)" />
        <rect x="11" y="11" width="11" height="11" rx="2.5" fill="#fff" />
        <rect x="26" y="11" width="11" height="11" rx="2.5" fill="#fff" />
        <rect x="11" y="26" width="11" height="11" rx="2.5" fill="#fff" />
        <rect
          x="26"
          y="26"
          width="11"
          height="11"
          rx="2.5"
          fill="none"
          stroke="#fff"
          strokeWidth="2"
          strokeDasharray="3 2.5"
        />
        <path d="M31.5 29.5v6M28.5 32.5h6" stroke="#fff" strokeWidth="2.25" strokeLinecap="round" />
      </>
    </Frame>
  );
}
