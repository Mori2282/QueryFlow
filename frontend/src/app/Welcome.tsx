import type { AppSettings } from "../api/contracts";
import { BrandMark, Icon } from "../components/Icon";
import { OpticalStage } from "../components/OpticalStage";
import { useOpticalMotion } from "../components/optics";
import { Badge, Button, ErrorState } from "../components/ui";
import type { CoreLabels } from "./core-labels";
import type { Labels } from "./labels";
import { pageLinks } from "./navigation";
import { type RuntimeStatus, useSaveSettings } from "./runtime";

const icons = ["spark", "terminal", "check"] as const;

export function Welcome({
  labels,
  content,
  settings,
  status,
}: {
  labels: Labels;
  content: CoreLabels["welcome"];
  settings: AppSettings | undefined;
  status: RuntimeStatus;
}) {
  const opticalMotion = useOpticalMotion();
  const save = useSaveSettings();
  const canSave = Boolean(settings) && status === "ready";

  return (
    <div className="welcome-shell">
      <header className="welcome-top">
        <div className="identity">
          <span className="identity-mark">
            <BrandMark />
          </span>
          <span>QueryFlow</span>
        </div>
        <div className="welcome-utilities">
          <div role="status">
            <Badge tone={status}>{labels[status]}</Badge>
          </div>
          <a className="button button--quiet" href={pageLinks.settings}>
            <Icon name="settings" />
            {labels.settings}
          </a>
        </div>
      </header>
      <main className="welcome-main" id="main-content" tabIndex={-1}>
        <section
          className="welcome-hero environment"
          ref={opticalMotion}
          aria-labelledby="welcome-title"
        >
          <div className="welcome-copy">
            <h1 id="welcome-title" tabIndex={-1}>
              {content.headline[0]} <span>{content.headline[1]}</span>
            </h1>
            <p>{content.description}</p>
            {settings?.onboarding_completed ? (
              <a className="button button--primary" href={pageLinks.overview}>
                {content.overview}
                <Icon name="arrow" />
              </a>
            ) : canSave ? (
              <Button
                variant="primary"
                busy={save.isPending}
                onClick={() =>
                  save.mutate(
                    { onboarding_completed: true },
                    {
                      onSuccess: () => {
                        location.hash = pageLinks.overview;
                      },
                    },
                  )
                }
              >
                {save.isPending ? content.saving : content.start}
                {!save.isPending && <Icon name="arrow" />}
              </Button>
            ) : (
              <a className="button button--primary" href={pageLinks.overview}>
                {content.continue}
                <Icon name="arrow" />
              </a>
            )}
            {save.isError && (
              <div className="welcome-save-error">
                <ErrorState>{content.unavailable}</ErrorState>
                <a className="button button--quiet" href={pageLinks.overview}>
                  {content.continue}
                </a>
              </div>
            )}
          </div>
          <OpticalStage />
        </section>
        <section
          className="welcome-flow material-smoked"
          aria-labelledby="workflow-title"
        >
          <h2 id="workflow-title">{content.flow}</h2>
          <ol>
            {icons.map((icon, index) => (
              <li key={icon}>
                <span className="flow-icon">
                  <Icon name={icon} />
                </span>
                <span>{content.steps[index]}</span>
              </li>
            ))}
          </ol>
        </section>
      </main>
    </div>
  );
}
