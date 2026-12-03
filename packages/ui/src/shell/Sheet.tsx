import { useEffect, useId, useRef, type KeyboardEvent, type ReactElement, type ReactNode, type RefObject } from "react";
import { Icon } from "./Icon";

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';

export interface SheetProps {
  readonly open: boolean;
  readonly title: string;
  /** Called on Escape, the close button or a backdrop click. */
  readonly onClose: () => void;
  /** Element that gets focus back when the sheet closes (usually the trigger). */
  readonly returnFocusRef: RefObject<HTMLElement | null>;
  /** `bottom` for mobile sheets, `start` for a slide-over drawer. */
  readonly side?: "bottom" | "start";
  readonly children: ReactNode;
}

/**
 * Modal sheet: `role="dialog"` + `aria-modal`, focus moves inside on open, Tab is kept inside,
 * Escape and the close button close it, and focus returns to `returnFocusRef`.
 */
export function Sheet({ open, title, onClose, returnFocusRef, side = "bottom", children }: SheetProps): ReactElement | null {
  const titleId = useId();
  const panel = useRef<HTMLDivElement>(null);
  const wasOpen = useRef(false);

  useEffect(() => {
    if (open) {
      wasOpen.current = true;
      const first = panel.current?.querySelector<HTMLElement>(FOCUSABLE);
      (first ?? panel.current)?.focus();
    } else if (wasOpen.current) {
      wasOpen.current = false;
      returnFocusRef.current?.focus();
    }
  }, [open, returnFocusRef]);

  if (!open) return null;

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>): void {
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      onClose();
      return;
    }
    if (event.key !== "Tab" || panel.current === null) return;
    const items = Array.from(panel.current.querySelectorAll<HTMLElement>(FOCUSABLE));
    const first = items[0];
    const last = items[items.length - 1];
    if (first === undefined || last === undefined) return;
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  return (
    <div className="zogo-sheet-layer" data-side={side}>
      <div className="zogo-sheet-backdrop" aria-hidden="true" onClick={onClose} />
      <div
        ref={panel}
        className="zogo-sheet zogo-glass"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        tabIndex={-1}
        onKeyDown={onKeyDown}
      >
        <div className="zogo-sheet__header">
          <h2 id={titleId} className="zogo-sheet__title">
            {title}
          </h2>
          <button type="button" className="zogo-button zogo-icon-button" data-variant="ghost" aria-label="Close" onClick={onClose}>
            <Icon name="close" />
          </button>
        </div>
        <div className="zogo-sheet__body">{children}</div>
      </div>
    </div>
  );
}
