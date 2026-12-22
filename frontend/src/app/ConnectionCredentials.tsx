import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";
import type { ConnectionProfile, CredentialStorage } from "../api/contracts";
import {
  clearConnectionCredential,
  getConnectionCredentialState,
  setConnectionCredential,
} from "../api/desktop";
import { Button, ErrorState, Select } from "../components/ui";
import { type ConnectionLabels, connectionError } from "./connection-labels";

export function ConnectionCredentials({
  profile,
  text,
}: {
  profile: ConnectionProfile;
  text: ConnectionLabels;
}) {
  const title = useId();
  const password = useRef<HTMLInputElement>(null);
  const [storage, setStorage] = useState<CredentialStorage>("windows");
  const [busy, setBusy] = useState(false);
  const [issue, setIssue] = useState<string>();
  const { id, revision } = profile;
  const client = useQueryClient();
  const state = useQuery({
    queryKey: ["desktop", "profile-credential", id, revision],
    queryFn: () => getConnectionCredentialState(id),
    retry: false,
  });

  async function act(remove: boolean) {
    if (busy) return;
    const secret = password.current?.value ?? "";
    if (password.current) password.current.value = "";
    if (!remove && !secret) return;
    setBusy(true);
    setIssue(undefined);
    try {
      if (remove) await clearConnectionCredential(id, { revision });
      else
        await setConnectionCredential(id, {
          revision,
          storage,
          password: secret,
        });
    } catch (error) {
      setIssue(connectionError(text, error));
    } finally {
      await state.refetch();
      void client.invalidateQueries({
        queryKey: ["desktop", "connection-probe", id],
      });
      setBusy(false);
    }
  }

  return (
    <section className="connection-credentials" aria-labelledby={title}>
      <h3 id={title}>{text.credentials}</h3>
      {state.data && (
        <p role="status">{text.secretStatus[state.data.status]}</p>
      )}
      {state.error && (
        <ErrorState>{connectionError(text, state.error)}</ErrorState>
      )}
      <form
        className="manual-form"
        onSubmit={(event) => {
          event.preventDefault();
          void act(false);
        }}
      >
        <div className="manual-grid">
          <label className="field">
            {text.password}
            <input
              ref={password}
              type="password"
              autoComplete="new-password"
              maxLength={512}
              required
              disabled={busy}
            />
          </label>
          <Select
            label={text.storageMode}
            value={storage}
            disabled={busy}
            onChange={(event) =>
              setStorage(
                event.target.value === "session" ? "session" : "windows",
              )
            }
          >
            <option value="windows">{text.windows}</option>
            <option value="session">{text.session}</option>
          </Select>
        </div>
        {storage === "session" && <p>{text.sessionHint}</p>}
        {issue && <ErrorState>{issue}</ErrorState>}
        <div className="discovery-actions">
          <Button type="submit" variant="primary" busy={busy}>
            {text.saveSecret}
          </Button>
          <Button
            variant="quiet"
            disabled={busy || state.data?.status === "missing"}
            onClick={() => void act(true)}
          >
            {text.removeSecret}
          </Button>
        </div>
      </form>
    </section>
  );
}
