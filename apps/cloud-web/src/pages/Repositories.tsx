import { ActionLink, Badge, BentoCell, BentoGrid, GlassCard, SampleBadge, RegionEmpty, RemoteView } from "@zogo/ui";
import type { ReactElement } from "react";
import { useRepositories, useRepository, useScanImports } from "../cloud/data";
import { formatTime, humanize } from "../cloud/present";
import { Page } from "../components/Frame";
import { Facts } from "../components/Parts";

export function RepositoriesPage(): ReactElement {
  const { state, reload } = useRepositories();
  return (
    <Page title="Repositories" description="Repositories connected to this workspace. Access is read-only.">
      <RemoteView
        state={state}
        onRetry={reload}
        loadingLabel="Loading repositories"
        errorTitle="Repositories unavailable"
        empty={(rows) =>
          rows.length === 0 ? (
            <RegionEmpty
              headingLevel={2}
              title="No repositories connected"
              description="A workspace admin connects a repository with a read-only credential reference. Scan files are then imported per repository. None are connected yet."
            />
          ) : null
        }
      >
        {(rows) => (
          <BentoGrid aria-label="Repositories">
            {rows.map((repository) => (
              <BentoCell key={repository.repository_id} span={{ lg: 4, md: 6 }}>
                <GlassCard
                  title={repository.full_name}
                  actions={
                    <>
                      <SampleBadge />
                      <Badge tone="neutral">{repository.provider_id}</Badge>
                    </>
                  }
                  footer={
                    <ActionLink to={`/repositories/${repository.repository_id}`} variant="secondary">
                      Open repository
                    </ActionLink>
                  }
                >
                  <Facts
                    items={[
                      ["Default branch", repository.default_branch],
                      ["Visibility", repository.visibility],
                      ["Criticality", repository.criticality],
                    ]}
                  />
                </GlassCard>
              </BentoCell>
            ))}
          </BentoGrid>
        )}
      </RemoteView>
    </Page>
  );
}

export function RepositoryDetailPage({ repositoryId }: { readonly repositoryId: string }): ReactElement {
  const repository = useRepository(repositoryId);
  const imports = useScanImports(repositoryId);
  return (
    <Page
      title="Repository"
      eyebrow="Repositories"
      actions={
        <ActionLink to="/repositories" arrow={false}>
          All repositories
        </ActionLink>
      }
    >
      <RemoteView state={repository.state} onRetry={repository.reload} loadingLabel="Loading repository" errorTitle="Repository unavailable" empty={() => null}>
        {(row) => (
          <BentoGrid aria-label="Repository details">
            <BentoCell span={{ lg: 5, md: 12 }}>
              <GlassCard title={row.full_name} description={`Provider: ${row.provider_id}`} actions={<SampleBadge />}>
                <Facts
                  items={[
                    ["Default branch", row.default_branch],
                    ["Visibility", row.visibility],
                    ["Criticality", row.criticality],
                  ]}
                />
              </GlassCard>
            </BentoCell>
            <BentoCell span={{ lg: 7, md: 12 }}>
              <GlassCard as="section" title="Imported scan files" description="Findings are derived only from these files." actions={<SampleBadge />}>
                <RemoteView
                  state={imports.state}
                  onRetry={imports.reload}
                  loadingLabel="Loading scan imports"
                  errorTitle="Scan imports unavailable"
                  headingLevel={3}
                  empty={(items) =>
                    items.length === 0 ? (
                      <RegionEmpty headingLevel={3} title="No scan files imported" description="Import a SARIF, pip-audit or npm audit file to produce findings." />
                    ) : null
                  }
                >
                  {(items) => (
                    <ul className="cloud-list">
                      {items.map((item) => (
                        <li key={item.import_id}>
                          <strong>{item.tool_name}</strong> {item.tool_version} · {humanize(item.format)} · {item.result_count} results
                          <br />
                          <span className="cloud-muted">Generated {formatTime(item.generated_at)}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </RemoteView>
              </GlassCard>
            </BentoCell>
          </BentoGrid>
        )}
      </RemoteView>
    </Page>
  );
}
