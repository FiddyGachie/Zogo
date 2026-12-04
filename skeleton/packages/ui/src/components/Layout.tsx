import { useId, type CSSProperties, type ReactElement, type ReactNode } from "react";
import { cx, type Tone } from "./cx";

export interface CardGridProps {
  /** Minimum card width before the grid wraps (any CSS length). Default `18rem`. */
  readonly minCardWidth?: string;
  readonly "aria-label"?: string;
  readonly children: ReactNode;
}

/**
 * Fluid grid: CSS grid `auto-fit` + `minmax`, inside a size container so cards that
 * ask for `span={2}` only widen when the container (not the viewport) has room.
 */
export function CardGrid({ minCardWidth, children, ...rest }: CardGridProps): ReactElement {
  const style: CSSProperties | undefined =
    minCardWidth === undefined ? undefined : ({ "--zogo-card-min": minCardWidth } as CSSProperties);
  const label = rest["aria-label"];
  return (
    <div className="zogo-card-grid-wrap">
      <div
        className="zogo-card-grid"
        style={style}
        {...(label === undefined ? {} : { role: "group", "aria-label": label })}
      >
        {children}
      </div>
    </div>
  );
}

export type HeadingLevel = 1 | 2 | 3 | 4 | 5 | 6;

function Heading({
  level,
  id,
  className,
  children,
}: {
  readonly level: HeadingLevel;
  readonly id?: string;
  readonly className: string;
  readonly children: ReactNode;
}): ReactElement {
  const Tag = `h${level}` as const;
  return (
    <Tag id={id} className={className}>
      {children}
    </Tag>
  );
}

export interface GlassCardProps {
  readonly as?: "article" | "section";
  /** Heading level of the card title; pick it from the surrounding outline. Default 2. */
  readonly headingLevel?: Exclude<HeadingLevel, 1>;
  readonly title: ReactNode;
  readonly description?: ReactNode;
  /** Header slot, shown beside the title (badges, buttons). */
  readonly actions?: ReactNode;
  readonly footer?: ReactNode;
  readonly tone?: Tone;
  readonly span?: 1 | 2;
  readonly id?: string;
  readonly children?: ReactNode;
}

export function GlassCard({
  as: Tag = "article",
  headingLevel = 2,
  title,
  description,
  actions,
  footer,
  tone = "neutral",
  span = 1,
  id,
  children,
}: GlassCardProps): ReactElement {
  const titleId = useId();
  return (
    <Tag
      className={cx("zogo-card", "zogo-glass")}
      data-tone={tone}
      data-span={span}
      id={id}
      aria-labelledby={titleId}
    >
      <div className="zogo-card__header">
        <div>
          <Heading level={headingLevel} id={titleId} className="zogo-card__title">
            {title}
          </Heading>
          {description !== undefined ? <p className="zogo-card__description">{description}</p> : null}
        </div>
        {actions !== undefined ? <div className="zogo-actions">{actions}</div> : null}
      </div>
      {children !== undefined ? <div className="zogo-card__body">{children}</div> : null}
      {footer !== undefined ? <div className="zogo-card__footer">{footer}</div> : null}
    </Tag>
  );
}

export interface PageHeaderProps {
  readonly title: ReactNode;
  readonly eyebrow?: ReactNode;
  readonly description?: ReactNode;
  readonly actions?: ReactNode;
}

/** The page's single `h1`. */
export function PageHeader({ title, eyebrow, description, actions }: PageHeaderProps): ReactElement {
  return (
    <div className="zogo-page-header">
      <div>
        {eyebrow !== undefined ? <p className="zogo-page-header__eyebrow">{eyebrow}</p> : null}
        <Heading level={1} className="zogo-page-header__title">
          {title}
        </Heading>
        {description !== undefined ? <p className="zogo-page-header__description">{description}</p> : null}
      </div>
      {actions !== undefined ? <div className="zogo-actions">{actions}</div> : null}
    </div>
  );
}
