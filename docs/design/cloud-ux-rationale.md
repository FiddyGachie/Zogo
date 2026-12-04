# ZOGO Cloud UX rationale

This describes what is built in `skeleton/packages/ui/src/{tokens,components,shell,styles}.css`, `skeleton/packages/ui/src/shell/*` and `apps/zogo-cloud/web/src/*`. It is not a roadmap.

## 1. Layout rationale

- One light theme with a soft blue gradient page background. Content sits on translucent "glass" cards (`.zogo-glass`) arranged in a bento grid.
- Navigation is a left glass rail on desktop and tablet and a bottom bar on mobile. Section navigation lives in the shell (`ZogoApp` `navigation` prop), not inside each page.
- Each page has one `h1` (`PageHeader`) followed by the scope strip. The scope (imported scan files only, read-only Git provider, no runtime telemetry) is stated once as a slim strip. The methodology is behind a native `<details>` disclosure, so it does not repeat on every card.
- Every data region goes through `RemoteView`, which renders exactly one of loading (`role=status`), error (`role=alert`, with retry), empty (with a next action) or success. `data-region-state` names the state.
- Copy avoids API terms. Identifiers appear only as "ID in UUID format" for lookups.

## 2. Bento grid

`BentoGrid` is `repeat(12, minmax(0, 1fr))`. Spans react to the grid's own width through container queries, so a collapsed or expanded rail does not break it.

| Container width  | Cell span                         |
| ---------------- | --------------------------------- |
| < 36rem          | 12 (single column)                |
| 36rem to < 62rem | `span.md` (defaults to `span.lg`) |
| ≥ 62rem          | `span.lg` (default 12)            |

Overview rows (`BentoSection`, each an `h2`):

| Row                  | Cells                                                                              |
| -------------------- | ---------------------------------------------------------------------------------- |
| Onboarding and scope | One 12-column cell: scope strip and the three-step workflow card                   |
| Workspace metrics    | Repositories, Findings: `lg 4 / md 6`. Risk: `lg 4 / md 12`                        |
| Look up records      | Recent missions, Remediation approvals: `lg 6 / md 6`. Each has an `IdLookupField` |

## 3. Breakpoints

| Viewport           | Navigation                                                                                            | Notes                                                                                     |
| ------------------ | ----------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------- |
| ≥ 1280px (`80rem`) | 248px glass rail with labels. A toggle collapses it to the 72px icon rail                             | Toggle has `aria-expanded`                                                                |
| 768 to 1279px      | 72px icon rail, labels visually hidden but kept in the accessibility tree. Toggle hidden              | Buttons and controls get a 44px minimum height (`--zogo-touch`)                           |
| < 768px (`48rem`)  | Rail hidden. Fixed bottom bar with up to 3 `mobilePrimary` items plus "More" (opens a bottom `Sheet`) | Header controls move into `MobileAccountSheet`. Glass is more opaque (0.92) with 8px blur |

There is no separate tablet drawer in use. The `Sheet` component supports `side="start"` for a slide-over drawer, but no screen uses it yet.

## 4. Tokens (`skeleton/packages/ui/src/tokens.css`)

| Group         | Token                                                            | Value                                                                                                  |
| ------------- | ---------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| Page          | `--zogo-bg-1/2/3`                                                | `#f4f7fb`, `#e0f2fe`, `#eef2ff` (two radial gradients over bg-1)                                       |
| Glass surface | `--zogo-glass-bg`                                                | `rgba(255,255,255,0.74)` (0.92 on mobile)                                                              |
|               | `--zogo-glass-bg-strong`                                         | `rgba(255,255,255,0.92)` (sheets)                                                                      |
| Blur          | `--zogo-blur`, `--zogo-saturate`                                 | `16px` (8px mobile), `1.4`                                                                             |
| Borders       | `--zogo-glass-border` / `--zogo-glass-edge`                      | `rgba(255,255,255,0.88)` / `rgba(148,163,184,0.22)` (inset 1px edge)                                   |
| Shadows       | `--zogo-shadow`                                                  | `0 1px 2px rgba(15,23,42,.04), 0 8px 24px rgba(15,23,42,.06)`                                          |
|               | `--zogo-shadow-raised`                                           | `0 2px 4px rgba(15,23,42,.06), 0 16px 40px rgba(15,23,42,.12)`                                         |
| Text          | `--zogo-text` / `--zogo-text-muted`                              | `#0f172a` / `#475569`                                                                                  |
| Controls      | `--zogo-control-border`, `--zogo-focus`                          | `#5f6f86` (3:1), `#0b3fb5` with white halo                                                             |
| Accent        | `--zogo-accent`                                                  | Cloud `#1d4ed8`, Home `#115e59`, Status Desk `#6d28d9` via `[data-app]`; wash is accent at 14%         |
| Tones         | `--zogo-tone-{neutral,success,warning,danger,info}-{bg,fg}`      | e.g. warning `#fef3c7` / `#78350f`                                                                     |
| Radii         | `--zogo-radius-sm/md/lg/pill`                                    | `0.5rem`, `0.75rem`, `1.25rem`, `999px`                                                                |
| Spacing       | `--zogo-space-1..6`                                              | `0.25rem`, `0.5rem`, `0.75rem`, then fluid clamps for 4, 5, 6 (`0.875-1rem`, `1-1.5rem`, `1.5-2.5rem`) |
| Type          | `--zogo-font`                                                    | System UI stack. Mono stack for IDs                                                                    |
|               | `--zogo-text-sm/base/lg/xl/2xl`                                  | Fluid clamps: `0.8125-0.875`, `0.9375-1`, `1.0625-1.25`, `1.25-1.625`, `1.5-2.25rem`. Line height 1.5  |
| Layout        | `--zogo-rail-wide/narrow`, `--zogo-bottom-nav-h`, `--zogo-touch` | `248px`, `72px`, `4rem`, `2.75rem`                                                                     |
| Motion        | `--zogo-dur-fast/base/slow`                                      | `120ms`, `200ms`, `320ms`. Easing `cubic-bezier(0.2,0,0,1)`                                            |

Text and background pairs are checked for WCAG 2.2 AA by `skeleton/packages/ui/src/tokens.test.ts`.

Fallbacks, all in `tokens.css`:

- `@supports not (backdrop-filter)`: glass becomes opaque white, blur 0.
- `prefers-reduced-transparency: reduce`: same opaque glass.
- `prefers-contrast: more`: opaque glass, dark borders, no shadows, dark muted text and control borders.
- `prefers-reduced-motion: reduce`: durations 0 and all transitions and animations off inside `.zogo-root`.

## 5. Icons

Material Symbols Outlined, self-hosted from the `material-symbols` npm package (0.49.0, see `docs/compatibility.md`), imported in `styles.css`. No third-party font origin.

Axis rules (`.zogo-icon` in `shell.css`):

- Default: `FILL 0, wght 400, GRAD 0, opsz 24`.
- `filled` (current nav item, active sample toggle, done and current workflow steps): `FILL 1, wght 500`.
- Size is `--zogo-icon-size` (1.25rem default, 1.5rem in nav).
- Icons are always `aria-hidden` and `translate="no"`. A visible text label or an accessible name on the control always accompanies them.
- `IconName` is the `MaterialSymbol` type, so an unknown name fails `tsc`.

Icon map in use:

| Place                                                                     | Icon                                                                              |
| ------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| Overview / Repositories / Findings / Risk report / Missions / Remediation | `dashboard` / `folder_shared` / `bug_report` / `shield` / `terminal` / `task_alt` |
| Bottom bar "More"                                                         | `more_horiz`                                                                      |
| Rail collapse / expand                                                    | `left_panel_close` / `left_panel_open`                                            |
| Scope strip, disclosure chevron                                           | `info`, `keyboard_arrow_down`                                                     |
| Action link arrow, lookup submit                                          | `arrow_forward`                                                                   |
| Sample toggle                                                             | `science`                                                                         |
| Workspace, account, sign out, sheet close                                 | `apartment`, `account_circle`, `logout`, `close`                                  |
| Workflow steps (done / current / upcoming / unknown)                      | `check_circle` / `pending` / `radio_button_unchecked` / `hourglass_empty`         |
| Import scan file action                                                   | `upload_file`                                                                     |

## 6. Sample mode

- Purpose: let a reviewer explore the interface with fictional data.
- Fixtures only: `apps/zogo-cloud/web/src/cloud/sample/fixtures.ts`. The hooks in `cloud/data.ts` pass `null` as the request path while sample mode is on, so no request is made. Live and sample data are never mixed on one screen. Turning it off issues a fresh live request.
- Labels: a `SAMPLE WORKSPACE` banner at the top of `<main>` with a "Return to live data" button, a `SAMPLE` text badge in page and card headers, and `SAMPLE:` prefixes on fixture titles.
- Fictional identifiers: `example-org/sample-*` repositories, `SAMPLE-*` rule IDs, `0.0.0-sample` tool versions, all-zero-prefix UUIDs (`00000000-0000-4000-8000-…`), no real CVE IDs or advisories.
- Production flag: `__ZOGO_SAMPLE_WORKSPACE__` is a Vite `define` from `@zogo/ui/vite/sampleWorkspace`. It is true for the dev server and Vitest, and false in production builds unless `VITE_ZOGO_SAMPLE_WORKSPACE=1`. `=0` disables it everywhere. When false, the fixture import folds away and `SampleToggle` renders nothing.
- State is in memory only (a reload starts on live data) and is reset on sign-out.
- Records not in the fixtures show "This record is not part of the sample workspace."

## 7. Accessibility

- Skip link, one `h1` per page, landmarks (`nav` with distinct labels for rail and compact bar, `main`, scope `section` with `aria-label`).
- `aria-current="page"` on the current nav link. Current state is not conveyed by colour alone: filled icon, heavier weight and a 3px accent bar on the rail.
- Rail: all links stay in the Tab order. Arrow Up/Down, Home and End also move focus (`nextNavIndex`).
- Collapsed labels are clipped, not removed. Count badges carry a screen-reader text ("3 items").
- `Sheet`: `role=dialog`, `aria-modal`, focus moves in, Tab is trapped, Escape and the close button close it, focus returns to the trigger.
- Visible 3px focus ring with a white halo on all interactive elements.
- Touch targets at least 44px on tablet and mobile.
- Lookup form: client-side UUID validation, inline error linked with `aria-describedby` and `aria-invalid`.
- Sample toggle is a `role=switch` with `aria-checked`. The On/Off text is decorative, state is the switch value.
- Loading is `role=status` with `aria-busy`. Errors are `role=alert`.
- Reduced motion, reduced transparency and increased contrast are handled (section 4).

## 8. Gaps checked against the brief

| Item                                       | Result                                                                                                                                                                  |
| ------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `@supports` fallback for `backdrop-filter` | Present, no change                                                                                                                                                      |
| Reduced-motion handling                    | Present, no change                                                                                                                                                      |
| Sample mode gated in production            | Present (build-time define), no change                                                                                                                                  |
| UUID validation on lookups                 | Present (`IdLookupField` uses `isUuid`), no change                                                                                                                      |
| API jargon in copy                         | Two strings fixed: "The API returned no evidence records…" (`pages/Findings.tsx`) and "The API returned no scenarios…" (`pages/Risk.tsx`) now say "No … are available". |
| Tablet drawer                              | Not implemented as a drawer. Tablet uses the icon rail. `Sheet side="start"` exists but is unused.                                                                      |

Remaining jargon: field hints mention "UUID format" on purpose, because users paste IDs. Developer comments are unchanged.

## 9. Adopting the shell in Home and Status Desk

Both apps render `ZogoApp` from `@zogo/ui` today without `navigation`, so they keep the existing top-bar layout. To adopt the rail and bottom bar:

1. `ZogoApp` props: `navigation` (a `ShellNavigation`) and optionally `sampleWorkspace={{ allowed }}`. Omit `sampleWorkspace` to keep sample mode off.
   - `ShellNavigation`: `{ label: string; items: NavItem[] }`.
   - `NavItem`: `to`, `label`, `icon: IconName`, optional `count`, `mobilePrimary` (max 3 used), `shortLabel`.
2. Set `data-app="home"` or `"status-desk"` for the accent. `tokens.css` already defines both.
3. Page structure, all from `@zogo/ui`:
   - `PageHeader` (`title`, `eyebrow`, `description`, `actions`) and `GlassCard` (`title`, `headingLevel`, `description`, `actions`, `footer`).
   - `BentoSection` (`title`, `headingLevel?`, `description?`) containing `BentoCell` (`span={{ lg, md }}`). `BentoGrid` is available on its own.
   - `ScopeStrip` (`label`, `items`, `methodologyLabel?`, `methodology?`).
   - `ActionLink` (`to`, `variant?`, `icon?`, `arrow?`, `size?`).
   - `IdLookupField` (`label`, `hint?`, `submitLabel`, `onSubmit(id)`, `invalidMessage?`).
   - `Icon` (`name`, `filled?`, `className?`).
   - `SampleBadge`, `SampleBanner`, `SampleToggle`, `useSampleMode`.
4. Data regions: Cloud's `RemoteView` and `RegionEmpty` live in `apps/zogo-cloud/web/src/components/Frame.tsx`. They are not in `@zogo/ui` yet. Home and Status Desk must either copy the pattern or move them into the package first.
5. Home must keep its `SIMULATED` labels. Reuse `SampleBadge` styling only for fixtures, not for simulator output.

## 10. Home and Status Desk

Both apps now pass `navigation` to `ZogoApp`, so they get the same rail and bottom bar as Cloud. `RemoteView` and `RegionEmpty` now live in `@zogo/ui` (`shell/Region.tsx`, typed props, exported from `index.ts`). Cloud imports them from there. Section 9 item 4 is therefore out of date: nothing needs to be copied.

### Icon maps

| App         | Route       | Label      | Icon        | Mobile bar |
| ----------- | ----------- | ---------- | ----------- | ---------- |
| Home        | `/`         | Households | `home`      | primary    |
| Status Desk | `/`         | Components | `dashboard` | primary    |
| Status Desk | `/notices`  | Notices    | `campaign`  | primary    |
| Status Desk | `/missions` | Missions   | `terminal`  | primary    |

Maps are in `apps/zogo-home/web/src/navigation.ts` and `apps/status-desk/web/src/navigation.ts`.

### Home

- Home has one list route (`/`). `/households/:id` and `/incidents/:id` need an ID, so they are not nav targets. The nav therefore has a single item.
- The `SIMULATED` banner and the Disclaimer_Text (strings from `apps/zogo-home/domain/zogo_home/claims.py`, unchanged) are shown together in a slim `ScopeStrip` labelled "Simulation scope", still the first element inside `<main>` (`data-testid="simulation-banner"`). The footer still carries the disclaimer. Per-record `SIMULATED` badges are unchanged.
- Households, sensors, incidents, signals and guidance cards sit in `BentoGrid`/`BentoCell`. Data regions go through `AsyncView`, which wraps `RemoteView`, so each region shows one of loading, error, empty or success.
- No sample mode was added to Home. Simulator output is already labelled `SIMULATED`; fixtures would blur that label.

### Status Desk

- The in-page `Nav` was removed. Section navigation comes from the shell.
- Components and mission detail use `RemoteView` through `toRemoteState` (`api/remote.ts`), which maps a TanStack Query result to loading, error or success. Pages use `BentoGrid`.
- No sample mode was added.

### Deviations

- Home's banner is a slim strip instead of a standalone bordered alert. A 4px warning-coloured edge on the strip keeps it distinct.
- Status Desk's `package.json` already resolved TypeScript `^7.0.2` and Vitest `^5.1.1` before this change. It does not pin 5.9.3 and 4.1.12. This change did not touch those versions.
