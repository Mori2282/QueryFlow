import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ErrorResponse, SettingsPatch } from "../api/contracts";
import {
  describeError,
  getSettings,
  getSystemInfo,
  updateSettings,
} from "../api/desktop";

const infoKey = ["desktop", "system-info"] as const;
const settingsKey = ["desktop", "settings"] as const;

export type RuntimeStatus = "connecting" | "ready" | "unavailable" | "error";

export function useRuntime() {
  const client = useQueryClient();
  const info = useQuery({
    queryKey: infoKey,
    queryFn: getSystemInfo,
    retry: (count, error) => {
      const failure = describeError(error);
      return (
        count < 26 &&
        client.getQueryData(infoKey) === undefined &&
        failure.retryable &&
        failure.code === "backend_unavailable"
      );
    },
    retryDelay: 500,
    refetchInterval: 8_000,
    staleTime: 4_000,
  });
  const status: RuntimeStatus = info.isError
    ? ["backend_unavailable", "ipc_unavailable"].includes(
        describeError(info.error).code,
      )
      ? "unavailable"
      : "error"
    : info.isSuccess
      ? "ready"
      : "connecting";
  return { info, status };
}

export function useSettings(ready: boolean) {
  return useQuery({
    queryKey: settingsKey,
    queryFn: getSettings,
    enabled: ready,
    staleTime: Number.POSITIVE_INFINITY,
  });
}

export function useSaveSettings() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (patch: SettingsPatch) => updateSettings(patch),
    onSuccess: (settings) => client.setQueryData(settingsKey, settings),
  });
}

export function failureFor(error: unknown): ErrorResponse | undefined {
  return error ? describeError(error) : undefined;
}
