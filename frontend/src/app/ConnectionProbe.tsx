import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type {
  ConnectionProfile,
  Locale,
  ProbeSnapshot,
} from "../api/contracts";
import {
  cancelConnectionProbe,
  describeError,
  getConnectionProbe,
  startConnectionProbe,
} from "../api/desktop";
import { Button, ErrorState } from "../components/ui";
import { probeLabels } from "./probe-labels";

function active(snapshot?: ProbeSnapshot | null) {
  return snapshot?.status === "running" || snapshot?.status === "cancelling";
}

export function ConnectionProbe({
  profile,
  locale,
  ready,
  observe = false,
}: {
  profile: ConnectionProfile;
  locale: Locale;
  ready: boolean;
  observe?: boolean;
}) {
  const { id, revision } = profile;
  const text = probeLabels[locale];
  const client = useQueryClient();
  const queryKey = ["desktop", "connection-probe", id] as const;
  const current = useQuery({
    queryKey,
    queryFn: () => getConnectionProbe(id),
    enabled: ready && (observe || client.getQueryData(queryKey) !== undefined),
    gcTime: Number.POSITIVE_INFINITY,
    retry: (count, error) => count < 2 && describeError(error).retryable,
    refetchInterval: ({ state }) =>
      active(state.data) && !state.error ? 420 : false,
  });
  const start = useMutation({
    mutationFn: () => startConnectionProbe(id, { revision }),
    onSuccess: (snapshot) => client.setQueryData(queryKey, snapshot),
  });
  const cancel = useMutation({
    mutationFn: (probeId: string) => cancelConnectionProbe(id, probeId),
    onSuccess: (snapshot) => client.setQueryData(queryKey, snapshot),
  });
  const probe = current.data;
  const stale =
    probe && (probe.profile_revision !== revision || probe.status === "stale");
  const running = probe ? active(probe) : false;
  const issue = start.error ?? cancel.error ?? current.error;
  const code = stale ? undefined : probe?.result?.code;
  const message = stale
    ? text.stale
    : start.isPending || probe?.status === "running"
      ? text.running
      : probe?.status === "cancelling"
        ? text.cancelling
        : code
          ? text.outcomes[code]
          : text.unverified;
  const tone =
    code === "ok"
      ? "ok"
      : stale || code === "password_required" || code === "driver_missing"
        ? "warn"
        : code && code !== "cancelled"
          ? "error"
          : undefined;

  return (
    <div className="connection-probe">
      <span
        className="source-state connection-probe-status"
        data-tone={tone}
        role="status"
      >
        {message}
      </span>
      {probe && !stale && running ? (
        <Button
          busy={cancel.isPending}
          disabled={!ready || probe.status === "cancelling"}
          onClick={() => cancel.mutate(probe.id)}
        >
          {text.cancel}
        </Button>
      ) : (
        <Button
          variant="primary"
          data-action="test-connection"
          busy={start.isPending}
          disabled={!ready || running}
          onClick={() => {
            cancel.reset();
            start.mutate();
          }}
        >
          {text.action}
        </Button>
      )}
      {issue && (
        <ErrorState>
          {describeError(issue).code === "connection_probe_busy"
            ? text.busy
            : text.probeFailed}
        </ErrorState>
      )}
    </div>
  );
}
