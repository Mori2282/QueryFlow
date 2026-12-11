import { Icon } from "../components/Icon";
import { OpticalStage } from "../components/OpticalStage";
import { useOpticalMotion } from "../components/optics";
import { Badge, Card } from "../components/ui";
import type { CoreLabels } from "./core-labels";
import type { Labels } from "./labels";
import { pageLinks } from "./navigation";
import type { useRuntime } from "./runtime";

export function Overview({
  labels,
  content,
  runtime,
}: {
  labels: Labels;
  content: CoreLabels["overview"];
  runtime: ReturnType<typeof useRuntime>;
}) {
  const opticalMotion = useOpticalMotion();
  const info = runtime.status === "ready" ? runtime.info.data : undefined;

  return (
    <div className="page core-page overview-page">
      <header className="page-header">
        <h1 tabIndex={-1}>{labels.overview}</h1>
        <p>{content.subtitle}</p>
      </header>
      <div className="overview-bento">
        <Card
          ref={opticalMotion}
          className="overview-hero environment"
          aria-labelledby="overview-hero-title"
        >
          <div className="overview-copy">
            <span className="environment-icon material-interactive">
              <Icon name="layers" />
            </span>
            <h2 id="overview-hero-title">{content.hero}</h2>
            <p>{content.intro}</p>
            <a className="button button--primary" href={pageLinks.sources}>
              {content.openCatalog}
              <Icon name="arrow" />
            </a>
          </div>
          <OpticalStage />
        </Card>
        <Card
          glass
          className="overview-health"
          aria-labelledby="overview-health-title"
        >
          <div className="tile-heading">
            <Icon name="activity" />
            <h2 id="overview-health-title">{content.system}</h2>
          </div>
          <Badge tone={runtime.status}>{labels[runtime.status]}</Badge>
          {info && (
            <dl className="overview-facts">
              <div>
                <dt>{labels.version}</dt>
                <dd>
                  <code>{info.app_version}</code>
                </dd>
              </div>
              <div>
                <dt>{labels.storage}</dt>
                <dd>
                  {info.storage === "ready" ? labels.stored : labels.notStored}
                </dd>
              </div>
            </dl>
          )}
          <a className="tile-link" href={pageLinks.system}>
            {labels.system}
            <Icon name="diagonal" />
          </a>
        </Card>
        <Card
          className="overview-connections"
          aria-labelledby="overview-connections-title"
        >
          <div className="tile-heading">
            <span className="tile-emblem">
              <Icon name="database" />
            </span>
            <h2 id="overview-connections-title">{content.connections}</h2>
          </div>
          <p>{content.empty}</p>
          <a className="tile-link" href={pageLinks.sources}>
            {labels.sources}
            <Icon name="arrow" />
          </a>
        </Card>
        <div className="overview-actions">
          <a className="action-tile material-smoked" href={pageLinks.settings}>
            <span className="tile-emblem">
              <Icon name="settings" />
            </span>
            <span>{content.quickSettings}</span>
            <Icon name="right" />
          </a>
          <a className="action-tile material-smoked" href={pageLinks.welcome}>
            <span className="tile-emblem">
              <Icon name="spark" />
            </span>
            <span>{content.about}</span>
            <Icon name="right" />
          </a>
        </div>
      </div>
    </div>
  );
}
