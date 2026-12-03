import { ActionLink, Badge, GlassCard, InlineNotice, SampleBadge, type HeadingLevel } from "@zogo/ui";
import type { ReactElement, ReactNode } from "react";
import type { EvidenceItem, Finding, RiskItem } from "../cloud/model";
import { formatTime, humanize, severityTone, stateTone } from "../cloud/present";
import { computeBreakdown, FACTOR_LABELS, readFactor, WEIGHTED_FACTORS } from "../cloud/risk";

export function SeverityBadge({ severity }: { readonly severity: string }): ReactElement {
  return <Badge tone={severityTone(severity)}>{humanize(severity)}</Badge>;
}

export function StateBadge({ state }: { readonly state: string }): ReactElement {
  return <Badge tone={stateTone(state)}>{humanize(state)}</Badge>;
}

export function Facts({ items }: { readonly items: readonly (readonly [string, ReactNode])[] }): ReactElement {
  return (
    <dl className="cloud-facts">
      {items.map(([term, value]) => (
        <div key={term}>
          <dt>{term}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Large metric with a label; the number is plain text so it reads naturally. */
export function Metric({ value, label }: { readonly value: ReactNode; readonly label: string }): ReactElement {
  return (
    <p className="cloud-metric">
      <span className="cloud-metric__value">{value}</span> <span className="cloud-metric__label">{label}</span>
    </p>
  );
}

/** Evidence is untrusted: source, locator and excerpt are rendered as text, never as markup or links. */
export function EvidenceList({ items }: { readonly items: readonly EvidenceItem[] }): ReactElement {
  return (
    <ul className="cloud-evidence">
      {items.map((item) => (
        <li key={item.evidence_id} id={`evidence-${item.evidence_id}`}>
          <p>
            <Badge tone="info">{item.label}</Badge> {item.stale ? <Badge tone="warning">stale</Badge> : <Badge tone="success">fresh</Badge>}
          </p>
          <p>
            <code>{item.locator}</code> <span className="cloud-muted">from {item.source}</span>
          </p>
          {item.excerpt !== "" ? <blockquote>{item.excerpt}</blockquote> : null}
          <p className="cloud-muted">Observed {formatTime(item.observed_at)}</p>
        </li>
      ))}
    </ul>
  );
}

export function FindingCard({ finding, headingLevel = 2 }: { readonly finding: Finding; readonly headingLevel?: Exclude<HeadingLevel, 1> }): ReactElement {
  return (
    <GlassCard
      headingLevel={headingLevel}
      title={finding.title}
      actions={
        <>
          <SampleBadge />
          <SeverityBadge severity={finding.severity} />
        </>
      }
      footer={
        <ActionLink to={`/findings/${finding.finding_id}`} variant="secondary">
          Open finding and evidence
        </ActionLink>
      }
    >
      <Facts
        items={[
          ["Type", humanize(finding.finding_type)],
          ["Rule", finding.rule_id],
          ["Status", <StateBadge key="s" state={finding.status} />],
          ["Risk", finding.risk === null ? "Not scored" : `${finding.risk.score} (${humanize(finding.risk.risk_band)})`],
          ["Evidence", `${finding.evidence.length} item${finding.evidence.length === 1 ? "" : "s"}`],
        ]}
      />
    </GlassCard>
  );
}

/**
 * Explainable score: a table of weighted factors whose points add up to the score, plus the
 * quality multiplier. Used unchanged for live and sample data.
 */
export function FactorBreakdown({ item }: { readonly item: RiskItem }): ReactElement {
  const breakdown = computeBreakdown(item.factors, item.factor_sources, item.score);
  if (!breakdown.complete) {
    const present = WEIGHTED_FACTORS.filter((key) => readFactor(item.factors, key) !== undefined);
    return (
      <div className="cloud-breakdown">
        <InlineNotice tone="warning">
          Breakdown unavailable: {breakdown.invalid.map((key) => FACTOR_LABELS[key]).join(", ")} {breakdown.invalid.length === 1 ? "is" : "are"} missing or not a
          value between 0 and 1. The reported score of {item.score} cannot be reproduced here.
        </InlineNotice>
        {present.length > 0 ? (
          <ul className="cloud-factors" aria-label="Reported factors">
            {present.map((key) => (
              <li key={key}>
                {FACTOR_LABELS[key]}: {readFactor(item.factors, key)}
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    );
  }
  return (
    <div className="cloud-breakdown">
      <table className="cloud-breakdown__table">
        <caption className="zogo-visually-hidden">Score breakdown: factor points add up to the score</caption>
        <thead>
          <tr>
            <th scope="col">Factor</th>
            <th scope="col">Value</th>
            <th scope="col">Weight</th>
            <th scope="col">Points</th>
          </tr>
        </thead>
        <tbody>
          {breakdown.rows.map((row) => (
            <tr key={row.key}>
              <th scope="row">
                {row.label}
                <span className="cloud-muted cloud-breakdown__source">source: {row.source}</span>
              </th>
              <td>
                <meter min={0} max={100} value={row.percent} aria-label={`${row.label} ${row.percent} percent`} /> {row.value}
              </td>
              <td>{row.weightPercent}%</td>
              <td className="cloud-breakdown__points">{row.points}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row" colSpan={3}>
              Score (sum of points)
            </th>
            <td className="cloud-breakdown__points">{breakdown.total}</td>
          </tr>
        </tfoot>
      </table>
      <p className="cloud-muted">
        Quality multiplier {breakdown.qualityMultiplier} = 0.5 + 0.5 × confidence {breakdown.quality[0]?.value} × freshness{" "}
        {breakdown.quality[1]?.value}. Points are 100 × weight × value × multiplier, rounded so they add up to the score.
      </p>
      {breakdown.matchesReported ? null : (
        <InlineNotice tone="warning">
          The recomputed score {breakdown.total} differs from the reported score {breakdown.reportedScore}. Check the scoring version (
          {item.scoring_version}).
        </InlineNotice>
      )}
    </div>
  );
}
