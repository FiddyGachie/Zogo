import { type ReactElement, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ZogoMark } from "./assets/Marks";
import { AppCard, CommandBlock, ExternalLink, Icon } from "./components";
import { type PortalConfig, repoDocUrl } from "./config";
import {
  DOC_GROUPS,
  NAV_ITEMS,
  NEW_APP_COMMAND,
  NOT_CLAIMED,
  PLATFORM_FEATURES,
  QUICK_STEPS,
  buildApps,
} from "./content";

function Header({ config }: { readonly config: PortalConfig }): ReactElement {
  const [open, setOpen] = useState(false);
  const toggle = useRef<HTMLButtonElement>(null);

  const close = useCallback((returnFocus: boolean) => {
    setOpen(false);
    if (returnFocus) toggle.current?.focus();
  }, []);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event: KeyboardEvent): void => {
      if (event.key === "Escape") close(true);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, close]);

  return (
    <header className="portal-header portal-glass">
      <a className="portal-brand" href="#top" aria-label="ZOGO home">
        <ZogoMark size={36} />
        <span className="portal-brand__word">ZOGO</span>
      </a>
      <button
        ref={toggle}
        type="button"
        className="portal-menu-toggle"
        aria-expanded={open}
        aria-controls="portal-nav"
        onClick={() => setOpen((value) => !value)}
      >
        <Icon name={open ? "close" : "menu"} />
        <span>Menu</span>
      </button>
      <nav id="portal-nav" aria-label="Primary" className="portal-nav" data-open={open}>
        <ul>
          {NAV_ITEMS.map((item) => (
            <li key={item.id}>
              <a href={`#${item.id}`} onClick={() => close(false)}>
                {item.label}
              </a>
            </li>
          ))}
          <li>
            <ExternalLink href={config.repoUrl}>GitHub</ExternalLink>
          </li>
        </ul>
      </nav>
    </header>
  );
}

function Hero({ config }: { readonly config: PortalConfig }): ReactElement {
  return (
    <section className="portal-hero" aria-labelledby="hero-title">
      <p className="portal-eyebrow">Project homepage</p>
      <h1 id="hero-title">Agents that do bounded work, and prove the outcome.</h1>
      <p className="portal-lead">
        ZOGO is a reusable full-stack foundation for applications whose agents do bounded real-world
        work and produce verifiable outcomes. Every mission keeps its evidence, its approvals and its
        verification, so a result is something you can check, not something you are told.
      </p>
      <div className="portal-actions">
        <a className="portal-btn portal-btn--primary" href="#get-started">
          <Icon name="rocket_launch" />
          Quick start
        </a>
        <a className="portal-btn portal-btn--secondary" href="#developers">
          <Icon name="construction" />
          Build your own app
        </a>
        <ExternalLink href={config.repoUrl} className="portal-btn portal-btn--ghost">
          View on GitHub
        </ExternalLink>
      </div>
    </section>
  );
}

function AppsSection({ config }: { readonly config: PortalConfig }): ReactElement {
  const apps = useMemo(() => buildApps(config), [config]);
  return (
    <section id="apps" className="portal-section" aria-labelledby="apps-title">
      <div className="portal-section__intro">
        <h2 id="apps-title">Apps built on one core</h2>
        <p>
          Each app has its own branding, data boundary and domain package. They share the mission
          engine, policy layer and UI shell.
        </p>
      </div>
      <div className="portal-grid portal-grid--apps">
        {apps.map((app) => (
          <AppCard key={app.key} app={app} />
        ))}
      </div>
    </section>
  );
}

function GetStarted({ config }: { readonly config: PortalConfig }): ReactElement {
  return (
    <section id="get-started" className="portal-section" aria-labelledby="start-title">
      <div className="portal-section__intro">
        <h2 id="start-title">Get started</h2>
        <p>
          Six steps from a fresh clone to a running, checked stack on your own machine. The full guide
          has the details, expected output and troubleshooting.
        </p>
        <ExternalLink href={repoDocUrl(config, "QUICK_START.md")} className="portal-link-strong">
          Read the full QUICK_START.md
        </ExternalLink>
      </div>
      <ol className="portal-steps">
        {QUICK_STEPS.map((step, index) => (
          <li key={step.id} className="portal-step portal-glass">
            <span className="portal-step__num" aria-hidden="true">
              {index + 1}
            </span>
            <div className="portal-step__body">
              <h3>{step.title}</h3>
              <p>{step.detail}</p>
              <CommandBlock command={step.command} label={`step ${index + 1}, ${step.title}`} />
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}

function Developers({ config }: { readonly config: PortalConfig }): ReactElement {
  return (
    <section id="developers" className="portal-section" aria-labelledby="dev-title">
      <div className="portal-section__intro">
        <h2 id="dev-title">What the core provides</h2>
        <p>
          The platform is domain-neutral. Domain logic lives in a domain package, so a new app adds its
          own policies, tools and verifiers without changing the core.
        </p>
      </div>
      <ul className="portal-bento">
        {PLATFORM_FEATURES.map((feature) => (
          <li
            key={feature.title}
            className="portal-bento__cell portal-glass"
            data-wide={feature.wide === true ? "true" : undefined}
          >
            <Icon name={feature.icon} filled />
            <h3>{feature.title}</h3>
            <p>{feature.body}</p>
          </li>
        ))}
      </ul>
      <div className="portal-cta portal-glass">
        <div>
          <h3>Build your own app</h3>
          <p>Generate a domain package from the template, then follow DEVELOPERS.md to register it.</p>
          <CommandBlock command={NEW_APP_COMMAND} label="create a new app" />
        </div>
        <ExternalLink href={repoDocUrl(config, "DEVELOPERS.md")} className="portal-btn portal-btn--primary">
          Open DEVELOPERS.md
        </ExternalLink>
      </div>
    </section>
  );
}

function Docs({ config }: { readonly config: PortalConfig }): ReactElement {
  return (
    <section id="docs" className="portal-section" aria-labelledby="docs-title">
      <div className="portal-section__intro">
        <h2 id="docs-title">Documentation</h2>
        <p>All documents live in the repository on GitHub.</p>
      </div>
      <div className="portal-grid portal-grid--docs">
        {DOC_GROUPS.map((group) => (
          <section key={group.id} className="portal-doc-group portal-glass" aria-labelledby={group.id}>
            <h3 id={group.id}>{group.title}</h3>
            <ul>
              {group.links.map((link) => (
                <li key={link.path}>
                  <ExternalLink href={repoDocUrl(config, link.path)}>
                    <code>{link.label}</code>
                  </ExternalLink>
                  <span className="portal-doc-note">{link.note}</span>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </section>
  );
}

function Footer({ config }: { readonly config: PortalConfig }): ReactElement {
  return (
    <footer className="portal-footer">
      <div className="portal-footer__inner">
        <p>
          Under active development; see{" "}
          <ExternalLink href={repoDocUrl(config, "MILESTONES.md")}>MILESTONES.md</ExternalLink>.
        </p>
        <p>
          <strong>What ZOGO does not claim:</strong> {NOT_CLAIMED}
        </p>
        <nav aria-label="Project links">
          <ul>
            <li>
              <ExternalLink href={config.repoUrl}>GitHub repository</ExternalLink>
            </li>
            <li>
              <ExternalLink href={repoDocUrl(config, "README.md")}>README</ExternalLink>
            </li>
            <li>
              <ExternalLink href={`${config.repoUrl}/tree/main`}>Source code</ExternalLink>
            </li>
          </ul>
        </nav>
        <p>Licence: no licence file is published in the repository yet.</p>
      </div>
    </footer>
  );
}

export function App({ config }: { readonly config: PortalConfig }): ReactElement {
  return (
    <div className="portal-root" id="top">
      <a className="portal-skip" href="#main">
        Skip to main content
      </a>
      <Header config={config} />
      <main id="main" tabIndex={-1}>
        <Hero config={config} />
        <AppsSection config={config} />
        <GetStarted config={config} />
        <Developers config={config} />
        <Docs config={config} />
      </main>
      <Footer config={config} />
    </div>
  );
}

export function ConfigError({ message }: { readonly message: string }): ReactElement {
  return (
    <main className="portal-config-error" id="main">
      <h1>The portal is misconfigured</h1>
      <p role="alert">{message}</p>
      <p>
        Fix the value in <code>apps/portal-web/.env.local</code> (see <code>.env.example</code>) and
        restart the dev server or rebuild.
      </p>
    </main>
  );
}
