import type { ReactElement } from "react";
import { Badge, Button } from "../components/Primitives";
import { CardGrid, GlassCard, PageHeader } from "../components/Layout";
import { InlineNotice } from "../components/States";
import { safeReturnTo, useLocation, useNavigate } from "../router";
import { SEEDED_IDENTITIES, type SeedIdentity } from "./seedIdentities";
import { useSession } from "./session";

export interface SignInPageProps {
  /** App name shown in the heading, e.g. "ZOGO Cloud". */
  readonly appName: string;
  /** Override the identity list (tests). Ignored in oidc mode. */
  readonly identities?: readonly SeedIdentity[];
}

/**
 * Sign-in content. Render it inside `AppShell` (ZogoApp does); it renders no `<main>`.
 * - local-test mode: the seeded development identities as cards.
 * - oidc mode: one "Continue with your organisation" button. No identity list, ever.
 */
export function SignInPage({ appName, identities = SEEDED_IDENTITIES }: SignInPageProps): ReactElement {
  const session = useSession();
  const location = useLocation();
  const navigate = useNavigate();
  const returnTo = safeReturnTo(new URLSearchParams(location.search).get("returnTo"));

  if (session.config.authMode === "oidc") {
    return (
      <>
        <PageHeader title={`Sign in to ${appName}`} description="Use your organisation account." />
        {session.notice !== null ? <InlineNotice tone="warning">{session.notice}</InlineNotice> : null}
        <GlassCard as="section" title="Single sign-on" description="You will be sent to your identity provider.">
          <div>
            <Button onClick={() => session.signInOidc(returnTo ?? "/")}>Continue with your organisation</Button>
          </div>
        </GlassCard>
      </>
    );
  }

  const suggested = session.config.defaultSubject;
  return (
    <>
      <PageHeader
        title={`Sign in to ${appName}`}
        description="Choose a seeded development identity. Each one belongs to different tenants and roles."
      />
      <InlineNotice tone="info">
        Development only: these identities exist in the local seed and are accepted only by an API running local-test
        authentication.
      </InlineNotice>
      {session.notice !== null ? <InlineNotice tone="warning">{session.notice}</InlineNotice> : null}
      <CardGrid aria-label="Seeded identities" minCardWidth="16rem">
        {identities.map((identity) => (
          <GlassCard
            key={identity.subject}
            headingLevel={2}
            title={identity.displayName}
            description={`Subject: ${identity.subject}`}
            actions={suggested === identity.subject ? <Badge tone="info">Suggested</Badge> : undefined}
            footer={
              <Button
                aria-label={`Sign in as ${identity.subject}`}
                onClick={() => {
                  session.signInLocal(identity.subject);
                  navigate(returnTo ?? "/", { replace: true });
                }}
              >
                Sign in as {identity.subject}
              </Button>
            }
          >
            <ul>
              {identity.memberships.map((membership) => (
                <li key={membership.id}>
                  {membership.name}: {membership.role}
                </li>
              ))}
            </ul>
          </GlassCard>
        ))}
      </CardGrid>
    </>
  );
}
