import type { ReactElement, ReactNode } from "react";
import { Icon } from "./Icon";

export interface ScopeStripProps {
  /** Accessible name of the strip, e.g. "Data scope". */
  readonly label: string;
  /** Short scope statements, shown inline separated by dots. */
  readonly items: readonly string[];
  /** Summary text of the disclosure. Default "Methodology". */
  readonly methodologyLabel?: string;
  /** Longer explanation, hidden until the user opens the disclosure. */
  readonly methodology?: ReactNode;
}

/**
 * Slim glass strip stating what the data covers. The methodology sits in a native
 * `<details>` disclosure (keyboard and screen-reader support built in), so it is said once
 * and does not crowd every card.
 */
export function ScopeStrip({ label, items, methodologyLabel = "Methodology", methodology }: ScopeStripProps): ReactElement {
  return (
    <section className="zogo-scope zogo-glass" aria-label={label}>
      <div className="zogo-scope__line">
        <Icon name="info" />
        <p className="zogo-scope__items">
          {items.map((item, index) => (
            <span key={item}>
              {index > 0 ? <span aria-hidden="true"> · </span> : null}
              {item}
              {index < items.length - 1 ? <span className="zogo-visually-hidden">.</span> : null}
            </span>
          ))}
        </p>
      </div>
      {methodology !== undefined ? (
        <details className="zogo-scope__details">
          <summary className="zogo-scope__summary">
            <span>{methodologyLabel}</span>
            <Icon name="keyboard_arrow_down" className="zogo-scope__chevron" />
          </summary>
          <div className="zogo-scope__body">{methodology}</div>
        </details>
      ) : null}
    </section>
  );
}
