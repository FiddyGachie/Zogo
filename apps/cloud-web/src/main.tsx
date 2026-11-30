import { Shell, parseFrontendEnv } from "@zogo/ui";
import "@zogo/ui/styles.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { useEffect, useState } from "react";
import type { ReactElement } from "react";

const config = parseFrontendEnv(import.meta.env);
const container = document.getElementById("root");
if (container === null) throw new Error("Missing #root element");

interface Finding {
  readonly finding_id: string;
  readonly title: string;
  readonly severity: string;
  readonly status: string;
  readonly risk: { readonly score: number; readonly risk_band: string } | null;
  readonly evidence: readonly { readonly locator: string; readonly excerpt: string }[];
  readonly limitations: readonly string[];
}

async function cloudRequest(
  auth: typeof config.auth,
  path: string,
  init: RequestInit = {},
): Promise<unknown> {
  const token = await auth.getToken();
  const headers = new Headers(init.headers);
  if (token !== null) headers.set("Authorization", `Bearer ${token}`);
  headers.set("X-Zogo-App", "cloud");
  headers.set("Accept", "application/json");
  const response = await fetch(`${config.baseUrl}/cloud${path}`, { ...init, headers });
  if (!response.ok) {
    throw new Error(`Cloud request failed (${response.status})`);
  }
  return response.json();
}

function CloudApp(): ReactElement {
  const [findings, setFindings] = useState<readonly Finding[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    void cloudRequest(config.auth, "/findings")
      .then((value) => setFindings(value as readonly Finding[]))
      .catch((cause: unknown) =>
        setError(cause instanceof Error ? cause.message : "Cloud data unavailable"),
      )
      .finally(() => setLoading(false));
  }, []);

  async function requestIssue(findingId: string): Promise<void> {
    try {
      setMessage("Requesting approval-gated remediation");
      await cloudRequest(config.auth, `/findings/${findingId}/remediations`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ remediation_type: "issue" }),
      });
      setMessage("Remediation is waiting for human approval");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Remediation request failed");
    }
  }

  return (
    <main className="zogo-cloud" aria-label="ZOGO Cloud security assessment">
      <section>
        <h2>Security findings</h2>
        <p>
          <strong>Scope:</strong> imported scan files only. GitHub is read-only and live
          provider verification is not claimed.
        </p>
        {loading ? <p role="status">Loading</p> : null}
        {error !== null ? <p role="alert">{error}</p> : null}
        {message !== null ? <p role="status">{message}</p> : null}
        {findings.length === 0 && !loading ? (
          <p>No findings are available. Import a scan file, then run an assessment.</p>
        ) : null}
        <ul>
          {findings.map((finding) => (
            <li key={finding.finding_id}>
              <h3>{finding.title}</h3>
              <p>
                Severity: {finding.severity} · Status: {finding.status}
                {finding.risk === null
                  ? ""
                  : ` · Risk: ${finding.risk.score} (${finding.risk.risk_band})`}
              </p>
              {finding.evidence.map((item) => (
                <p key={`${finding.finding_id}:${item.locator}`}>
                  Evidence <code>{item.locator}</code>: {item.excerpt}
                </p>
              ))}
              <p>Limitations: {finding.limitations.join(", ")}</p>
              <button type="button" onClick={() => void requestIssue(finding.finding_id)}>
                Request issue remediation
              </button>
            </li>
          ))}
        </ul>
      </section>
    </main>
  );
}

createRoot(container).render(
  <StrictMode>
    <Shell title="ZOGO Cloud" auth={config.auth} baseUrl={config.baseUrl} />
    <CloudApp />
  </StrictMode>,
);
