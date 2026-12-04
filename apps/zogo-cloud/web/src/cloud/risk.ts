/**
 * Deterministic risk-score breakdown, mirroring `apps/zogo-cloud/domain/zogo_cloud/risk/scorer.py`
 * (scoring version `cloud-risk-v1`):
 *
 *   b = 0.30·e + 0.25·x + 0.20·p + 0.25·c
 *   q = 0.50 + 0.50·k·f
 *   score = floor(100·b·q + 0.5)
 *
 * Exact integer (BigInt) arithmetic is used so the browser reproduces the server result bit for
 * bit. Per-factor points are 100·wᵢ·vᵢ·q, rounded with the largest-remainder method so the
 * integer points add up exactly to the recomputed score. The same code renders live and sample
 * data. Pure: no React, no I/O.
 */

export type FactorKey = "e" | "x" | "p" | "c" | "k" | "f";
export type WeightedFactorKey = "e" | "x" | "p" | "c";

export const WEIGHTED_FACTORS: readonly WeightedFactorKey[] = [
  "e",
  "x",
  "p",
  "c",
];
export const QUALITY_FACTORS: readonly ("k" | "f")[] = ["k", "f"];

/** Weights in hundredths (0.30 -> 30). */
export const FACTOR_WEIGHTS: Readonly<Record<WeightedFactorKey, number>> = {
  e: 30,
  x: 25,
  p: 20,
  c: 25,
};

export const FACTOR_LABELS: Readonly<Record<FactorKey, string>> = {
  e: "Exposure",
  x: "Exploitability evidence",
  p: "Privilege",
  c: "Asset criticality",
  k: "Confidence",
  f: "Freshness",
};

/** The API may key factors by letter or by name; both are accepted. */
const FACTOR_ALIASES: Readonly<Record<FactorKey, readonly string[]>> = {
  e: ["e", "exposure"],
  x: ["x", "exploitability"],
  p: ["p", "privilege"],
  c: ["c", "criticality"],
  k: ["k", "confidence"],
  f: ["f", "freshness"],
};

export function readFactor(
  map: Readonly<Record<string, string>>,
  key: FactorKey,
): string | undefined {
  for (const alias of FACTOR_ALIASES[key]) {
    const value = map[alias];
    if (value !== undefined) return value;
  }
  return undefined;
}

const SCALE = 10_000n; // factors carry at most 4 decimal places (server quantizes to 0.0001)
const DECIMAL = /^(?:0(?:\.(\d{1,4}))?|1(?:\.0{1,4})?|\.(\d{1,4}))$/;

/** Parses a factor in [0, 1] with up to 4 decimals into ten-thousandths. Null when invalid. */
export function parseFactor(raw: string): bigint | null {
  const value = raw.trim();
  const match = DECIMAL.exec(value);
  if (match === null) return null;
  if (value.startsWith("1")) return SCALE;
  return BigInt((match[1] ?? match[2] ?? "").padEnd(4, "0"));
}

/** Mirrors `risk_band` in scorer.py. */
export function riskBand(score: number): string {
  if (score >= 85) return "critical";
  if (score >= 65) return "high";
  if (score >= 40) return "medium";
  if (score >= 15) return "low";
  return "informational";
}

export interface BreakdownRow {
  readonly key: WeightedFactorKey;
  readonly label: string;
  /** Factor value as sent, e.g. "0.8000". */
  readonly value: string;
  /** 0-100 for a meter. */
  readonly percent: number;
  readonly weightPercent: number;
  /** Integer points; the rows add up to `total`. */
  readonly points: number;
  readonly source: string;
}

export interface QualityRow {
  readonly key: "k" | "f";
  readonly label: string;
  readonly value: string;
  readonly percent: number;
  readonly source: string;
}

export type RiskBreakdown =
  | {
      readonly complete: true;
      readonly rows: readonly BreakdownRow[];
      readonly quality: readonly QualityRow[];
      /** q formatted to 4 decimals. */
      readonly qualityMultiplier: string;
      /** Recomputed score; equals the sum of `rows[].points`. */
      readonly total: number;
      readonly reportedScore: number;
      readonly matchesReported: boolean;
    }
  | {
      readonly complete: false;
      /** Factors that are missing or not a decimal in [0, 1]. */
      readonly invalid: readonly FactorKey[];
      readonly reportedScore: number;
    };

function percentOf(units: bigint): number {
  return Number((units * 100n + SCALE / 2n) / SCALE);
}

function formatUnits(numerator: bigint, denominator: bigint): string {
  // 4-decimal half-up formatting of numerator/denominator (non-negative).
  const scaled = (numerator * 10_000n * 2n + denominator) / (denominator * 2n);
  const whole = scaled / 10_000n;
  const frac = (scaled % 10_000n).toString().padStart(4, "0");
  return `${whole.toString()}.${frac}`;
}

interface ParsedFactors {
  readonly values: Readonly<Record<FactorKey, bigint>>;
  readonly raw: Readonly<Record<FactorKey, string>>;
}

function parseAll(
  factors: Readonly<Record<string, string>>,
): ParsedFactors | readonly FactorKey[] {
  const invalid: FactorKey[] = [];
  const values: Partial<Record<FactorKey, bigint>> = {};
  const raw: Partial<Record<FactorKey, string>> = {};
  for (const key of [...WEIGHTED_FACTORS, ...QUALITY_FACTORS]) {
    const text = readFactor(factors, key);
    const parsed = text === undefined ? null : parseFactor(text);
    if (text === undefined || parsed === null) invalid.push(key);
    else {
      values[key] = parsed;
      raw[key] = text;
    }
  }
  if (invalid.length > 0) return invalid;
  return {
    values: values as Record<FactorKey, bigint>,
    raw: raw as Record<FactorKey, string>,
  };
}

/** Recomputes the score from factors, or null when a factor is missing or invalid. */
export function recomputeScore(
  factors: Readonly<Record<string, string>>,
): number | null {
  const breakdown = computeBreakdown(factors, {}, 0);
  return breakdown.complete ? breakdown.total : null;
}

/**
 * Builds the explainable breakdown. `reportedScore` is the API's score; the result says
 * whether the browser reproduces it.
 */
export function computeBreakdown(
  factors: Readonly<Record<string, string>>,
  sources: Readonly<Record<string, string>>,
  reportedScore: number,
): RiskBreakdown {
  const parsed = parseAll(factors);
  if (Array.isArray(parsed))
    return {
      complete: false,
      invalid: parsed as readonly FactorKey[],
      reportedScore,
    };
  const { values, raw } = parsed as ParsedFactors;

  // q = (1e8 + k·f) / 2e8 in ten-thousandth units; 100·wᵢ(/100)·vᵢ(/1e4)·q  =>  Nᵢ / D.
  const qNumerator = SCALE * SCALE + values.k * values.f; // q = qNumerator / (2·SCALE²)
  const denominator = 2n * SCALE * SCALE * SCALE; // 100 · (1/100) · (1/SCALE) · 1/(2·SCALE²)
  const numerators = WEIGHTED_FACTORS.map(
    (key) => BigInt(FACTOR_WEIGHTS[key]) * values[key] * qNumerator,
  );
  const sum = numerators.reduce((acc, n) => acc + n, 0n);
  const total = Number((sum + denominator / 2n) / denominator);

  const floors = numerators.map((n) => n / denominator);
  const remainders = numerators.map((n, index) => ({
    index,
    rem: n % denominator,
  }));
  let missing = total - Number(floors.reduce((acc, n) => acc + n, 0n));
  const points = floors.map(Number);
  // Largest remainder first; ties keep factor order. Deterministic.
  remainders.sort((a, b) =>
    a.rem === b.rem ? a.index - b.index : a.rem > b.rem ? -1 : 1,
  );
  for (const { index } of remainders) {
    if (missing <= 0) break;
    points[index] = (points[index] ?? 0) + 1;
    missing -= 1;
  }

  const sourceOf = (key: FactorKey): string => {
    for (const alias of FACTOR_ALIASES[key]) {
      const value = sources[alias];
      if (value !== undefined) return value;
    }
    return "not stated";
  };

  return {
    complete: true,
    rows: WEIGHTED_FACTORS.map((key, index) => ({
      key,
      label: FACTOR_LABELS[key],
      value: raw[key],
      percent: percentOf(values[key]),
      weightPercent: FACTOR_WEIGHTS[key],
      points: points[index] ?? 0,
      source: sourceOf(key),
    })),
    quality: QUALITY_FACTORS.map((key) => ({
      key,
      label: FACTOR_LABELS[key],
      value: raw[key],
      percent: percentOf(values[key]),
      source: sourceOf(key),
    })),
    qualityMultiplier: formatUnits(qNumerator, 2n * SCALE * SCALE),
    total,
    reportedScore,
    matchesReported: total === reportedScore,
  };
}
