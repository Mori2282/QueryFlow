import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import type { ConnectionProfile, Locale, ReadPreview } from "../api/contracts";
import {
  cancelReadCheck,
  confirmReadCheck,
  getReadCheck,
  getReadStatus,
  previewReadCheck,
} from "../api/desktop";
import { Button, ErrorState } from "../components/ui";

const en = {
  catalog: "Catalog",
  none: "not loaded",
  running: "Loading",
  cancelling: "Cancelling",
  ready: "loaded",
  failed: "Unavailable",
  stale: "Out of date",
  execution: "SQL Server read access",
  unavailable:
    "A matching DBA admission and a dedicated READ_ONLY database are required.",
  refresh: "Reload the published schema in Schema Explorer.",
  select_key: "Select and save the primary key in Schema Explorer.",
  changed:
    "Access or scope changed. Refresh the catalog and select the key again.",
  until: "Available until",
  action: "Check read access",
  confirm: "Run this query",
  close: "Close",
  cancel: "Cancel query",
  limits: "No parameters · Row limit",
  bytes: "bytes",
  seconds: "s",
  first: "First primary key in ascending order",
  outcome: {
    value: "First key",
    empty: "The table is empty.",
    running: "Reading…",
    cancelled: "Cancelled",
    timeout: "Timed out",
    stale: "Access changed. Results withdrawn.",
    failed: "Could not read the key.",
  },
  error: "Check the scope and access, then request a new preview.",
};
const labels: Record<Locale, typeof en> = {
  en,
  ru: {
    catalog: "Каталог",
    none: "не загружен",
    running: "Загрузка",
    cancelling: "Отмена",
    ready: "загружен",
    failed: "Недоступен",
    stale: "Устарел",
    execution: "Чтение SQL Server",
    unavailable:
      "Нужны допуск администратора и выделенная база в режиме READ_ONLY.",
    refresh: "Обновите опубликованную схему в разделе «Схема данных».",
    select_key:
      "Выберите первичный ключ в разделе «Схема данных» и сохраните область.",
    changed:
      "Допуск или область изменились. Обновите каталог и выберите ключ заново.",
    until: "Доступно до",
    action: "Проверить чтение",
    confirm: "Выполнить этот запрос",
    close: "Закрыть",
    cancel: "Отменить запрос",
    limits: "Без параметров · Лимит строк",
    bytes: "байт",
    seconds: "с",
    first: "Первое значение первичного ключа по возрастанию",
    outcome: {
      value: "Первый ключ",
      empty: "Таблица пуста.",
      running: "Чтение…",
      cancelled: "Запрос отменён",
      timeout: "Время ожидания истекло",
      stale: "Условия изменились. Результат недоступен.",
      failed: "Не удалось прочитать ключ.",
    },
    error: "Проверьте область и допуск, затем откройте предпросмотр заново.",
  },
};

type Props = { profile: ConnectionProfile; locale: Locale };
export function ReadCheck({ profile, locale }: Props) {
  const text = labels[locale];
  const status = useQuery({
    queryKey: ["desktop", "read-status", profile.id, profile.revision],
    queryFn: () => getReadStatus(profile.id),
    gcTime: 0,
    retry: false,
    refetchInterval: ({ state }) =>
      state.data?.availability === "ready" ? 1000 : 10000,
  });
  const info = status.isError ? undefined : status.data;
  const available =
    info?.availability === "ready" &&
    info.profile_revision === profile.revision &&
    info.scope_revision &&
    info.valid_until;
  return (
    <div className="read-check">
      <span>
        {text.catalog} ·{" "}
        {status.isPending
          ? text.running
          : status.isError
            ? text.failed
            : text[info?.catalog ?? "none"]}
      </span>
      <span>
        {text.execution} ·{" "}
        {available ? (
          <>
            {text.until}{" "}
            <time dateTime={available}>
              {new Intl.DateTimeFormat(locale, {
                dateStyle: "short",
                timeStyle: "long",
              }).format(new Date(available))}
            </time>
          </>
        ) : status.isPending ? (
          text.running
        ) : !info ? (
          text.failed
        ) : info.availability === "ready" || info.availability === "stale" ? (
          text.changed
        ) : (
          text[info.availability]
        )}
      </span>
      {available && info?.scope_revision && (
        <CheckAction
          key={info.scope_revision}
          profile={profile}
          locale={locale}
          scope={info.scope_revision}
        />
      )}
    </div>
  );
}

function CheckAction({ profile, locale, scope }: Props & { scope: string }) {
  const text = labels[locale];
  const preview = useMutation({
    mutationFn: () => previewReadCheck(profile.id, { scope_revision: scope }),
    retry: false,
    gcTime: 0,
  });
  return (
    <>
      <Button
        data-action="preview-read"
        busy={preview.isPending}
        onClick={() => preview.mutate()}
      >
        {text.action}
      </Button>
      {preview.error && <ErrorState>{text.error}</ErrorState>}
      {preview.data && (
        <ReadDialog
          profile={profile}
          locale={locale}
          preview={preview.data}
          dismiss={preview.reset}
        />
      )}
    </>
  );
}

function ReadDialog({
  profile,
  locale,
  preview,
  dismiss,
}: Props & { preview: ReadPreview; dismiss: () => void }) {
  const text = labels[locale];
  const { id, settings } = profile;
  const title = useId();
  const dialog = useRef<HTMLDialogElement>(null);
  const [expired, setExpired] = useState(false);
  const active = useRef<string | null>(null);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    const node = dialog.current;
    if (!node?.open) node?.showModal();
    const timer = setTimeout(
      () => setExpired(true),
      preview.expires_in_seconds * 1000,
    );
    return () => {
      mounted.current = false;
      clearTimeout(timer);
      if (active.current)
        void cancelReadCheck(id, active.current).catch(() => {});
    };
  }, [id, preview.expires_in_seconds]);
  const start = useMutation({
    mutationFn: async () => {
      const job = await confirmReadCheck(id, {
        validation_id: preview.validation_id,
        query_version: preview.query_version,
        canonical_version: preview.canonical_version,
        consent: true,
      });
      if (job.outcome === "running") {
        if (mounted.current) active.current = job.id;
        else await cancelReadCheck(id, job.id);
      }
      return job.id;
    },
    gcTime: 0,
    retry: false,
  });
  const jobId = start.data;
  const status = useQuery({
    queryKey: ["desktop", "read-check", id, jobId],
    queryFn: () => getReadCheck(id, jobId ?? ""),
    enabled: !!jobId,
    retry: false,
    gcTime: 0,
    refetchInterval: ({ state }) =>
      state.error
        ? false
        : state.data?.outcome === "running"
          ? 250
          : state.data?.outcome === "value" || state.data?.outcome === "empty"
            ? 1000
            : false,
  });
  const cancel = useMutation({
    mutationFn: (job: string) => cancelReadCheck(id, job),
    gcTime: 0,
    retry: false,
  });
  const result = status.isError ? undefined : status.data;
  const running =
    jobId && !status.error && (!result || result.outcome === "running");
  useEffect(() => {
    if (result && result.outcome !== "running") active.current = null;
  }, [result]);
  return (
    <dialog
      className="dialog read-dialog"
      ref={dialog}
      aria-labelledby={title}
      onClose={dismiss}
    >
      <header className="dialog-header">
        <h2 id={title}>{text.action}</h2>
      </header>
      <div className="dialog-content">
        <div>
          <strong>
            <bdi>{settings.name}</bdi>
          </strong>{" "}
          ·{" "}
          <bdi>
            {settings.host}:{settings.port} / {settings.database}
          </bdi>
        </div>
        <div>
          {text.first} ·{" "}
          <bdi>
            {preview.schema_name}.{preview.relation}.{preview.column}
          </bdi>
        </div>
        <pre dir="ltr">
          <code>{preview.canonical_sql}</code>
        </pre>
        <small>
          {text.limits} {preview.rows} · {preview.result_bytes} {text.bytes} ·{" "}
          {preview.timeout_seconds} {text.seconds}
        </small>
        <div role="status">
          {result ? (
            <>
              {text.outcome[result.outcome]}
              {result.outcome === "value" && <strong> · {result.value}</strong>}
            </>
          ) : running ? (
            text.outcome.running
          ) : null}
        </div>
        {(start.error ||
          status.error ||
          cancel.error ||
          (expired && start.isIdle)) && <ErrorState>{text.error}</ErrorState>}
        <div className="dialog-actions">
          <Button onClick={() => dialog.current?.close()}>{text.close}</Button>
          {running ? (
            <Button
              busy={cancel.isPending}
              disabled={cancel.isSuccess}
              onClick={() => cancel.mutate(jobId)}
            >
              {text.cancel}
            </Button>
          ) : (
            (start.isIdle || start.isPending) && (
              <Button
                variant="primary"
                data-action="confirm-read"
                disabled={expired}
                busy={start.isPending}
                onClick={() => start.mutate()}
              >
                {text.confirm}
              </Button>
            )
          )}
        </div>
      </div>
    </dialog>
  );
}
