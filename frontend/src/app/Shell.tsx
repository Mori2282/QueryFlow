import type { ReactNode } from "react";
import { BrandMark, Icon, type IconName } from "../components/Icon";
import { Badge, IconButton } from "../components/ui";
import type { Labels } from "./labels";
import { type Page, pageLinks, useShell } from "./navigation";
import type { RuntimeStatus } from "./runtime";

const pages = {
  overview: "workspace",
  sources: "database",
  settings: "settings",
  appearance: "palette",
  system: "activity",
} as const;
const future = {
  schema: "schema",
  ai: "spark",
  reports: "reports",
} as const satisfies Record<string, IconName>;

export function Shell({
  page,
  labels,
  status,
  children,
}: {
  page: Exclude<Page, "welcome">;
  labels: Labels;
  status: RuntimeStatus;
  children: ReactNode;
}) {
  const { compact, toggle } = useShell();
  return (
    <div className="app-shell" data-compact={compact}>
      <button
        type="button"
        className="skip-link"
        onClick={() => document.getElementById("main-content")?.focus()}
      >
        {labels.skip}
      </button>
      <aside className="sidebar material-frosted">
        <a className="identity" href={pageLinks.welcome} title={labels.welcome}>
          <span className="identity-mark">
            <BrandMark />
          </span>
          <span className="identity-label">QueryFlow</span>
        </a>
        <nav className="shell-nav" aria-label={labels.navigation}>
          <ul className="active-routes" data-page={page}>
            {(Object.keys(pages) as (keyof typeof pages)[]).map((id) => (
              <li key={id}>
                <a
                  href={pageLinks[id]}
                  className="nav-item"
                  aria-current={page === id ? "page" : undefined}
                  title={compact ? labels[id] : undefined}
                >
                  <Icon name={pages[id]} />
                  <span>{labels[id]}</span>
                </a>
              </li>
            ))}
          </ul>
          <div className="nav-divider" />
          <p className="nav-group-label">{labels.planned}</p>
          <ul>
            {(Object.keys(future) as (keyof typeof future)[]).map((id) => (
              <li
                key={id}
                className="nav-item nav-item--planned"
                aria-disabled="true"
                title={`${labels[id]} · ${labels.planned}`}
              >
                <Icon name={future[id]} />
                <span>{labels[id]}</span>
              </li>
            ))}
          </ul>
        </nav>
      </aside>
      <div className="shell-body">
        <header className="topbar">
          <div className="trail">
            <IconButton
              icon="sidebar"
              onClick={toggle}
              label={compact ? labels.expand : labels.collapse}
              aria-expanded={!compact}
            />
            <span className="trail-rule" />
            <span className="trail-brand">QueryFlow</span>
            <Icon name="right" />
            <span aria-current="location">{labels[page]}</span>
          </div>
          <div role="status" className="topbar-status">
            <Badge tone={status}>{labels[status]}</Badge>
          </div>
        </header>
        <main className="main" id="main-content" tabIndex={-1}>
          {children}
        </main>
      </div>
    </div>
  );
}
