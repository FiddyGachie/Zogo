import { useId, type CSSProperties, type ReactElement, type ReactNode } from "react";
import type { HeadingLevel } from "../components/Layout";

/** Column span (1-12) on the 12-column bento grid. */
export type BentoColumns = 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12;

export interface BentoSpan {
  /** Grid container at least 62rem wide (desktop content area). Default 12. */
  readonly lg?: BentoColumns;
  /** Grid container 36rem to 62rem wide (tablet, or desktop with little room). Default: `lg`. */
  readonly md?: BentoColumns;
}

export interface BentoGridProps {
  readonly "aria-label"?: string;
  readonly children: ReactNode;
}

/**
 * 12-column grid, `repeat(12, minmax(0, 1fr))`. Spans react to the grid's own width through a
 * container query, so a collapsed or expanded rail never breaks the layout. Below 36rem every
 * cell spans all 12 columns (single column).
 */
export function BentoGrid({ children, ...rest }: BentoGridProps): ReactElement {
  const label = rest["aria-label"];
  return (
    <div className="zogo-bento-wrap">
      <div className="zogo-bento" {...(label === undefined ? {} : { role: "group", "aria-label": label })}>
        {children}
      </div>
    </div>
  );
}

export interface BentoCellProps {
  readonly span?: BentoSpan;
  readonly children: ReactNode;
}

export function BentoCell({ span = {}, children }: BentoCellProps): ReactElement {
  const lg = span.lg ?? 12;
  const md = span.md ?? lg;
  const style = { "--zogo-span-lg": String(lg), "--zogo-span-md": String(md) } as CSSProperties;
  return (
    <div className="zogo-bento__cell" style={style}>
      {children}
    </div>
  );
}

export interface BentoSectionProps {
  readonly title: string;
  readonly headingLevel?: Exclude<HeadingLevel, 1>;
  readonly description?: ReactNode;
  readonly children: ReactNode;
}

/** A labelled bento row: a section with a small heading and its own grid. */
export function BentoSection({ title, headingLevel = 2, description, children }: BentoSectionProps): ReactElement {
  const id = useId();
  const Tag = `h${headingLevel}` as const;
  return (
    <section className="zogo-bento-section" aria-labelledby={id}>
      <div className="zogo-bento-section__header">
        <Tag id={id} className="zogo-bento-section__title">
          {title}
        </Tag>
        {description !== undefined ? <p className="zogo-bento-section__description">{description}</p> : null}
      </div>
      <BentoGrid>{children}</BentoGrid>
    </section>
  );
}
