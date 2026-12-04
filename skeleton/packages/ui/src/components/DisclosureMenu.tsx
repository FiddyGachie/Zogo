import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type FocusEvent,
  type KeyboardEvent,
  type ReactElement,
  type ReactNode,
} from "react";

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

export interface DisclosureMenuProps {
  /** Visible trigger content. */
  readonly label: ReactNode;
  /** Accessible name of the opened panel. */
  readonly panelLabel: string;
  readonly align?: "start" | "end";
  /** Panel content; call `close` after an action to dismiss the panel and return focus. */
  readonly children: ReactNode | ((close: () => void) => ReactNode);
}

/**
 * Disclosure pattern (button + `aria-expanded` panel), not an ARIA `menu`, so plain
 * Tab/Shift+Tab navigation works. Opening moves focus into the panel; Escape closes
 * it and returns focus to the trigger; moving focus or clicking outside closes it.
 */
export function DisclosureMenu({ label, panelLabel, align = "start", children }: DisclosureMenuProps): ReactElement {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  const close = useCallback((returnFocus: boolean) => {
    setOpen(false);
    if (returnFocus) trigger.current?.focus();
  }, []);

  useEffect(() => {
    if (!open) return;
    panel.current?.querySelector<HTMLElement>(FOCUSABLE)?.focus();
    const onPointerDown = (event: PointerEvent | MouseEvent): void => {
      if (root.current !== null && event.target instanceof Node && !root.current.contains(event.target)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    return () => document.removeEventListener("mousedown", onPointerDown);
  }, [open]);

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>): void {
    if (open && event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      close(true);
    }
  }

  function onBlur(event: FocusEvent<HTMLDivElement>): void {
    const next = event.relatedTarget;
    if (open && next instanceof Node && root.current !== null && !root.current.contains(next)) setOpen(false);
  }

  return (
    <div className="zogo-menu" data-align={align} ref={root} onKeyDown={onKeyDown} onBlur={onBlur}>
      <button
        ref={trigger}
        type="button"
        className="zogo-button"
        data-variant="secondary"
        aria-expanded={open}
        aria-controls={open ? panelId : undefined}
        onClick={() => setOpen((value) => !value)}
      >
        {label}
      </button>
      {open ? (
        <div id={panelId} ref={panel} role="group" aria-label={panelLabel} className="zogo-menu__panel zogo-glass">
          {typeof children === "function" ? children(() => close(true)) : children}
        </div>
      ) : null}
    </div>
  );
}
