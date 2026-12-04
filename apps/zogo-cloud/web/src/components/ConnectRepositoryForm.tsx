import { ActionLink, Button, Field, GlassCard, InlineNotice, Input, LoadingState, RegionEmpty, SampleBadge, Select } from "@zogo/ui";
import { useEffect, useRef, type ReactElement } from "react";
import { useSampleActive } from "../cloud/data";
import {
  ATTESTATION_HELP,
  FULL_NAME_HINTS,
  LOCAL_NOTICE,
  PROVIDERS_UNAVAILABLE,
  PROVIDER_LABELS,
  canConnectRepository,
  describeCredentialCheck,
  useCapabilities,
  useConnectRepository,
  useRole,
  type Capabilities,
  type ConnectForm,
  type ProviderId,
} from "../forms";

const NO_CAPABILITIES: Capabilities = {
  providers: [],
  scan_formats: [],
  max_scan_bytes: 1,
  forecast_horizon_days_options: [],
  remediation_types_by_provider: {},
};

function Summary({ form }: { readonly form: ConnectForm }): ReactElement | null {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (form.focusSignal > 0) ref.current?.focus();
  }, [form.focusSignal]);
  const { summary } = form;
  if (summary === null) return null;
  return (
    <div ref={ref} role="alert" tabIndex={-1} className="cloud-form-alert" data-testid="connect-error-summary">
      <p>
        <strong>{summary.message}</strong>
      </p>
      {summary.code === "credential_write_scope_detected" && summary.scopes.length > 0 ? (
        <p>
          Offending scopes: <span className="cloud-mono">{summary.scopes.join(", ")}</span>
        </p>
      ) : null}
      {summary.correlationId !== undefined ? <p className="cloud-muted">Correlation ID: {summary.correlationId}</p> : null}
    </div>
  );
}

function Success({ form }: { readonly form: ConnectForm }): ReactElement | null {
  if (form.result === null) return null;
  const check = describeCredentialCheck(form.result.checkResult);
  return (
    <div role="status" className="cloud-form-success">
      <p>
        <strong>Repository connected.</strong>
      </p>
      <dl className="cloud-facts">
        <div>
          <dt>Repository ID</dt>
          <dd>{form.result.repositoryId}</dd>
        </div>
        <div>
          <dt>Name</dt>
          <dd>{form.result.fullName}</dd>
        </div>
        <div>
          <dt>Credential check</dt>
          <dd>{check.label}</dd>
        </div>
      </dl>
      {check.limitation !== null ? <p>{check.limitation}</p> : null}
      <ActionLink to={`/repositories/${form.result.repositoryId}`} variant="secondary">
        Open repository
      </ActionLink>
    </div>
  );
}

interface FormProps {
  readonly capabilities: Capabilities;
  readonly disabled: boolean;
  readonly onConnected?: () => void;
}

/** The form itself. `disabled` keeps every control inert (sample workspace, providers unavailable). */
export function ConnectRepositoryForm({ capabilities, disabled, onConnected }: FormProps): ReactElement {
  const form = useConnectRepository(capabilities, onConnected);
  const pending = form.status === "pending";
  const provider = form.provider;
  const hint = provider === null ? "Choose a provider first." : FULL_NAME_HINTS[provider.provider_id];
  return (
    <form onSubmit={(event) => void form.submit(event)} noValidate className="cloud-form" aria-busy={pending || undefined}>
      <Summary form={form} />
      <Success form={form} />
      <fieldset className="cloud-fieldset" disabled={disabled || pending}>
        <legend className="zogo-visually-hidden">Repository connection</legend>
        <Select
          label="Provider"
          required
          value={provider?.provider_id ?? ""}
          error={form.errors["provider_id"]}
          onChange={(event) => form.setProvider(event.target.value as ProviderId)}
        >
          {provider === null ? <option value="">No provider available</option> : null}
          {form.providers.map((item) => (
            <option key={item.provider_id} value={item.provider_id}>
              {PROVIDER_LABELS[item.provider_id]}
              {item.provider_id === "local_checkout" ? " (LOCAL, development only)" : ""}
            </option>
          ))}
        </Select>
        {form.unavailable.length > 0 ? (
          <ul className="cloud-muted cloud-plain-list" aria-label="Unavailable providers">
            {form.unavailable.map((item) => (
              <li key={item.provider_id}>
                {PROVIDER_LABELS[item.provider_id]} is not available{item.reason !== null ? `: ${item.reason}` : "."}
              </li>
            ))}
          </ul>
        ) : null}
        {provider?.provider_id === "gitlab" && form.instances.length > 0 ? (
          <Select
            label="GitLab instance"
            required
            value={form.instance}
            error={form.errors["provider_instance"]}
            onChange={(event) => form.setInstance(event.target.value)}
          >
            {form.instances.map((label) => (
              <option key={label} value={label}>
                {label}
              </option>
            ))}
          </Select>
        ) : null}
        <Input
          label="Repository name"
          required
          hint={hint}
          error={form.errors["full_name"]}
          value={form.values.fullName}
          autoComplete="off"
          spellCheck={false}
          autoCapitalize="off"
          maxLength={512}
          onChange={(event) => form.setFullName(event.target.value)}
        />
        {form.isLocal ? (
          <InlineNotice tone="warning">{LOCAL_NOTICE}</InlineNotice>
        ) : provider !== null ? (
          <>
            <Input
              label="Credential variable name (a name on the ZOGO server, not the token)"
              required
              type="text"
              hint="The name of an environment variable that holds the read-only token on the server, for example ZOGO_CLOUD_GITHUB_TOKEN_ZOGO. The token itself is never entered here."
              error={form.errors["credential_ref"]}
              value={form.values.credentialRef}
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              maxLength={64}
              onChange={(event) => form.setCredentialRef(event.target.value)}
            />
            <Field label="I attest that this credential is read-only" hint={ATTESTATION_HELP} error={form.errors["read_only_attestation"]}>
              {(control) => (
                <input
                  {...control}
                  type="checkbox"
                  className="cloud-checkbox"
                  checked={form.values.attested}
                  onChange={(event) => form.setAttested(event.target.checked)}
                />
              )}
            </Field>
          </>
        ) : null}
        <div className="cloud-form__actions">
          {form.canUseExample ? (
            <Button type="button" variant="secondary" onClick={form.useExample}>
              Use the example repository
            </Button>
          ) : null}
          <Button type="submit" loading={pending} loadingLabel="Connecting" disabled={disabled || provider === null}>
            Connect repository
          </Button>
        </div>
      </fieldset>
    </form>
  );
}

/** The card on `/repositories`: role gate, sample gate, capabilities states, then the form. */
export function ConnectRepositoryPanel({ onConnected }: { readonly onConnected?: () => void }): ReactElement | null {
  const role = useRole();
  const sample = useSampleActive();
  const allowed = role.status === "known" && canConnectRepository(role.role);
  const capabilities = useCapabilities(allowed && !sample);
  if (!allowed) return null;

  let body: ReactElement;
  if (sample) {
    body = (
      <>
        <InlineNotice tone="info">SAMPLE workspace: connecting a repository is disabled and nothing is sent.</InlineNotice>
        <ConnectRepositoryForm capabilities={NO_CAPABILITIES} disabled />
      </>
    );
  } else if (capabilities.state.status === "loading") {
    body = <LoadingState label="Loading" skeletons={1} />;
  } else if (capabilities.state.status === "error") {
    body = (
      <>
        <div role="alert" className="cloud-form-alert">
          <p>
            <strong>{PROVIDERS_UNAVAILABLE}</strong>
          </p>
          <p>{capabilities.state.message}</p>
          {capabilities.state.correlationId !== undefined ? <p className="cloud-muted">Correlation ID: {capabilities.state.correlationId}</p> : null}
          <Button variant="secondary" onClick={capabilities.retry}>
            Try again
          </Button>
        </div>
        <ConnectRepositoryForm capabilities={NO_CAPABILITIES} disabled />
      </>
    );
  } else if (capabilities.state.status === "empty") {
    body = (
      <RegionEmpty
        headingLevel={3}
        title="No providers are enabled"
        description="This deployment has no Git provider enabled, so a repository cannot be connected."
      />
    );
  } else {
    body = <ConnectRepositoryForm capabilities={capabilities.state.data} disabled={false} {...(onConnected === undefined ? {} : { onConnected })} />;
  }

  return (
    <GlassCard
      as="section"
      title="Connect a repository"
      description="Access is read-only. The credential stays on the server; you enter only the name of its variable."
      actions={<SampleBadge />}
    >
      {body}
    </GlassCard>
  );
}
