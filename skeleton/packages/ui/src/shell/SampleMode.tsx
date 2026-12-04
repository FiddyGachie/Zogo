import { createContext, useContext, useMemo, useState, type ReactElement, type ReactNode } from "react";
import { Icon } from "./Icon";

/**
 * Sample workspace mode: the app shows client-side fictional fixtures instead of API data.
 * Rules (docs/design/cloud-ux-rationale.md): fixtures never go to the API, live and sample data
 * are never mixed on one screen, every sample screen is labelled SAMPLE in text, and the mode
 * only exists when the app passes `allowed` (local/test builds or an explicit build flag).
 */
export interface SampleModeValue {
  /** The build allows sample mode at all. */
  readonly allowed: boolean;
  /** Sample fixtures are shown instead of live data. Always false when not allowed. */
  readonly enabled: boolean;
  setEnabled(next: boolean): void;
}

const DISABLED: SampleModeValue = { allowed: false, enabled: false, setEnabled: () => undefined };

const SampleModeContext = createContext<SampleModeValue>(DISABLED);

export interface SampleModeProviderProps {
  readonly allowed: boolean;
  /** Test seam: start enabled. Ignored when not allowed. */
  readonly initialEnabled?: boolean;
  readonly children: ReactNode;
}

/** Holds the mode in memory only (not persisted), so a reload always starts on live data. */
export function SampleModeProvider({ allowed, initialEnabled = false, children }: SampleModeProviderProps): ReactElement {
  const [enabled, setEnabledState] = useState(allowed && initialEnabled);
  const value = useMemo<SampleModeValue>(
    () => (allowed ? { allowed, enabled, setEnabled: setEnabledState } : DISABLED),
    [allowed, enabled],
  );
  return <SampleModeContext.Provider value={value}>{children}</SampleModeContext.Provider>;
}

/** Outside a provider this returns a disabled value, so apps without sample mode need nothing. */
export function useSampleMode(): SampleModeValue {
  return useContext(SampleModeContext);
}

export interface SampleToggleProps {
  readonly label?: string;
}

/** Header switch. Renders nothing when the build does not allow sample mode. */
export function SampleToggle({ label = "Load Sample Workspace" }: SampleToggleProps): ReactElement | null {
  const { allowed, enabled, setEnabled } = useSampleMode();
  if (!allowed) return null;
  return (
    <button
      type="button"
      role="switch"
      aria-checked={enabled}
      className="zogo-button zogo-sample-toggle"
      data-variant="secondary"
      onClick={() => setEnabled(!enabled)}
    >
      <Icon name="science" filled={enabled} />
      <span>{label}</span>
      <span className="zogo-sample-toggle__state" aria-hidden="true">
        {enabled ? "On" : "Off"}
      </span>
    </button>
  );
}

/** Text label for any sample value or card. Renders nothing outside sample mode. */
export function SampleBadge(): ReactElement | null {
  const { enabled } = useSampleMode();
  if (!enabled) return null;
  return <span className="zogo-badge zogo-sample-badge">SAMPLE</span>;
}

export interface SampleBannerProps {
  readonly children?: ReactNode;
}

/** Page-level notice shown at the top of `<main>` while sample mode is on. */
export function SampleBanner({ children }: SampleBannerProps): ReactElement | null {
  const { enabled, setEnabled } = useSampleMode();
  if (!enabled) return null;
  return (
    <div className="zogo-sample-banner" role="note" aria-label="Sample workspace">
      <p>
        <strong>SAMPLE WORKSPACE.</strong>{" "}
        {children ?? "Fictional data for exploring the interface. It is not from your workspace and nothing is sent to the API."}
      </p>
      <button type="button" className="zogo-button" data-variant="secondary" data-size="sm" onClick={() => setEnabled(false)}>
        Return to live data
      </button>
    </div>
  );
}
