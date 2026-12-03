import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useState,
  type ReactElement,
  type ReactNode,
} from "react";
import { ApiError } from "../api";
import { Button } from "./Primitives";
import { cx, type Tone } from "./cx";
import type { HeadingLevel } from "./Layout";

function StateHeading({ level, children }: { readonly level: HeadingLevel; readonly children: ReactNode }): ReactElement {
  const Tag = `h${level}` as const;
  return <Tag className="zogo-state__title">{children}</Tag>;
}

export interface EmptyStateProps {
  readonly title: string;
  readonly description?: ReactNode;
  readonly action?: ReactNode;
  readonly headingLevel?: HeadingLevel;
}

/** Nothing to show yet. Always say what to do next via `description` or `action`. */
export function EmptyState({ title, description, action, headingLevel = 2 }: EmptyStateProps): ReactElement {
  return (
    <section className={cx("zogo-state", "zogo-glass")} data-kind="empty" aria-label={title}>
      <StateHeading level={headingLevel}>{title}</StateHeading>
      {description !== undefined ? <p>{description}</p> : null}
      {action}
    </section>
  );
}

export interface ErrorStateProps {
  readonly title?: string;
  readonly error: { readonly message: string } | string;
  /** Falls back to the correlation id carried by an `ApiError`. */
  readonly correlationId?: string | undefined;
  readonly onRetry?: () => void;
  readonly headingLevel?: HeadingLevel;
}

/** Shows the error message and correlation id so the user can quote it to support. */
export function ErrorState({
  title = "Something went wrong",
  error,
  correlationId,
  onRetry,
  headingLevel = 2,
}: ErrorStateProps): ReactElement {
  const message = typeof error === "string" ? error : error.message;
  const id = correlationId ?? (error instanceof ApiError ? error.error?.correlation_id : undefined);
  return (
    <section className={cx("zogo-state", "zogo-glass")} data-kind="error" role="alert">
      <StateHeading level={headingLevel}>{title}</StateHeading>
      <p>{message}</p>
      {id !== undefined ? <p className="zogo-state__meta">Correlation ID: {id}</p> : null}
      {onRetry !== undefined ? (
        <Button variant="secondary" onClick={onRetry}>
          Try again
        </Button>
      ) : null}
    </section>
  );
}

export interface LoadingStateProps {
  readonly label?: string;
  /** Number of skeleton cards. Default 3. */
  readonly skeletons?: number;
}

export function LoadingState({ label = "Loading", skeletons = 3 }: LoadingStateProps): ReactElement {
  return (
    <div role="status" aria-busy="true" data-kind="loading">
      <span className="zogo-visually-hidden">{label}</span>
      <div className="zogo-card-grid-wrap" aria-hidden="true">
        <div className="zogo-card-grid">
          {Array.from({ length: skeletons }, (_, index) => (
            <div key={index} className="zogo-skeleton zogo-glass" />
          ))}
        </div>
      </div>
    </div>
  );
}

/** Inline banner for a message that belongs to a form or page section. */
export function InlineNotice({
  tone = "warning",
  children,
}: {
  readonly tone?: Exclude<Tone, "neutral" | "success">;
  readonly children: ReactNode;
}): ReactElement {
  return (
    <p className="zogo-notice" data-tone={tone} role={tone === "danger" ? "alert" : "status"}>
      {children}
    </p>
  );
}

/* ---------- Toasts / aria-live status region ---------- */

export interface Toast {
  readonly id: number;
  readonly tone: Exclude<Tone, "neutral" | "info">;
  readonly message: string;
}

export interface ToastApi {
  push(message: string, tone?: Toast["tone"]): void;
  dismiss(id: number): void;
}

interface ToastContextValue extends ToastApi {
  readonly toasts: readonly Toast[];
}

const ToastContext = createContext<ToastContextValue | null>(null);

export function ToastProvider({ children }: { readonly children: ReactNode }): ReactElement {
  const [toasts, setToasts] = useState<readonly Toast[]>([]);
  const [next, setNext] = useState(1);
  const push = useCallback(
    (message: string, tone: Toast["tone"] = "success") => {
      setToasts((current) => [...current, { id: next, tone, message }]);
      setNext((value) => value + 1);
    },
    [next],
  );
  const dismiss = useCallback((id: number) => setToasts((current) => current.filter((t) => t.id !== id)), []);
  const value = useMemo(() => ({ toasts, push, dismiss }), [toasts, push, dismiss]);
  return <ToastContext.Provider value={value}>{children}</ToastContext.Provider>;
}

/** Push confirmation or failure messages; they stay until dismissed (no timed disappearance). */
export function useToast(): ToastApi {
  const context = useContext(ToastContext);
  if (context === null) throw new Error("useToast must be used inside <ToastProvider> (ZogoApp provides one).");
  return context;
}

/**
 * The live region is always mounted so assistive technology announces additions.
 * Errors use `role="alert"`; everything else `role="status"`.
 */
export function ToastRegion(): ReactElement {
  const context = useContext(ToastContext);
  const toasts = context?.toasts ?? [];
  return (
    <div className="zogo-toasts" aria-live="polite" aria-relevant="additions">
      {toasts.map((toast) => (
        <div
          key={toast.id}
          className="zogo-toast zogo-glass"
          data-tone={toast.tone}
          role={toast.tone === "danger" ? "alert" : "status"}
        >
          <span>{toast.message}</span>
          <Button variant="ghost" size="sm" onClick={() => context?.dismiss(toast.id)} aria-label="Dismiss message">
            Dismiss
          </Button>
        </div>
      ))}
    </div>
  );
}
