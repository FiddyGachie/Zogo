import {
  type ReactElement,
  type ReactNode,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { CloudMark, HomeMark, StatusDeskMark, YourAppMark } from "./assets/Marks";
import type { AppCardData, AppKey } from "./content";

/** Decorative Material Symbols Outlined icon. Always paired with visible text by the caller. */
export function Icon({
  name,
  filled = false,
}: {
  readonly name: string;
  readonly filled?: boolean;
}): ReactElement {
  return (
    <span
      className="material-symbols-outlined portal-icon"
      data-filled={filled ? "true" : undefined}
      aria-hidden="true"
    >
      {name}
    </span>
  );
}

/** Link that leaves the portal: opens in a new tab and says so in text. */
export function ExternalLink({
  href,
  className,
  children,
}: {
  readonly href: string;
  readonly className?: string;
  readonly children: ReactNode;
}): ReactElement {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      {...(className === undefined ? {} : { className })}
    >
      {children}
      <Icon name="arrow_outward" />
      <span className="portal-sr-only"> (opens in a new tab)</span>
    </a>
  );
}

type CopyState = "idle" | "copied" | "failed";

/** Copy button with an announced result. Never reports success unless the clipboard call resolved. */
export function CopyButton({
  text,
  label,
}: {
  readonly text: string;
  readonly label: string;
}): ReactElement {
  const [state, setState] = useState<CopyState>("idle");
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  useEffect(
    () => () => {
      if (timer.current !== undefined) clearTimeout(timer.current);
    },
    [],
  );

  const copy = useCallback(async () => {
    let next: CopyState = "failed";
    try {
      await navigator.clipboard.writeText(text);
      next = "copied";
    } catch {
      next = "failed";
    }
    setState(next);
    if (timer.current !== undefined) clearTimeout(timer.current);
    timer.current = setTimeout(() => setState("idle"), 3000);
  }, [text]);

  return (
    <>
      <button
        type="button"
        className="portal-copy"
        aria-label={`Copy ${label}`}
        onClick={() => {
          void copy();
        }}
      >
        <Icon name={state === "copied" ? "check" : "content_copy"} filled={state === "copied"} />
        <span aria-hidden="true">{state === "copied" ? "Copied" : "Copy"}</span>
      </button>
      <span className="portal-sr-only" role="status">
        {state === "copied"
          ? `Copied ${label} to the clipboard`
          : state === "failed"
            ? `Could not copy ${label}. Select the text and copy it manually.`
            : ""}
      </span>
      {state === "failed" ? (
        <span className="portal-copy-error" aria-hidden="true">
          Copy failed. Select the text instead.
        </span>
      ) : null}
    </>
  );
}

export function CommandBlock({
  command,
  label,
}: {
  readonly command: string;
  readonly label: string;
}): ReactElement {
  return (
    <div className="portal-command">
      <pre tabIndex={0} aria-label={`Commands: ${label}`}>
        <code>{command}</code>
      </pre>
      <CopyButton text={command} label={label} />
    </div>
  );
}

const APP_MARKS: Readonly<Record<AppKey, (props: { size?: number }) => ReactElement>> = {
  cloud: CloudMark,
  home: HomeMark,
  "status-desk": StatusDeskMark,
  "your-app": YourAppMark,
};

export function AppCard({ app }: { readonly app: AppCardData }): ReactElement {
  const Mark = APP_MARKS[app.key];
  const headingId = `app-${app.key}`;
  return (
    <article className="portal-app-card portal-glass" data-app-key={app.key} aria-labelledby={headingId}>
      <div className="portal-app-card__head">
        <Mark size={48} />
        <div>
          <h3 id={headingId}>{app.name}</h3>
          <p className="portal-app-card__tagline">{app.tagline}</p>
        </div>
      </div>
      <p>{app.description}</p>
      {app.notice === undefined ? null : (
        <p className="portal-notice" role="note">
          <Icon name="info" filled />
          <span>{app.notice}</span>
        </p>
      )}
      {app.command === undefined ? null : <CommandBlock command={app.command} label="create a new app" />}
      <div className="portal-actions">
        <ExternalLink href={app.openUrl} className="portal-btn portal-btn--accent">
          {app.openLabel}
          <span className="portal-sr-only"> {app.isApp ? `for ${app.name}` : ""}</span>
        </ExternalLink>
        <ExternalLink href={app.readmeUrl} className="portal-btn portal-btn--ghost">
          {app.readmeLabel}
          <span className="portal-sr-only"> for {app.name}</span>
        </ExternalLink>
      </div>
      {app.isApp ? (
        <p className="portal-app-card__url">
          Local address: <code>{app.openUrl}</code>. Start the stack first (see Get started).
        </p>
      ) : null}
    </article>
  );
}
