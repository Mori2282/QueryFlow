import type { ComponentProps, ReactNode } from "react";
import { Icon, type IconName } from "./Icon";

export function Button({
  variant = "secondary",
  busy,
  children,
  disabled,
  ...props
}: ComponentProps<"button"> & {
  variant?: "primary" | "secondary" | "quiet";
  busy?: boolean;
}) {
  return (
    <button
      type="button"
      className={`button button--${variant}`}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      {...props}
    >
      {busy && <Spinner />}
      {children}
    </button>
  );
}

export function IconButton({
  icon,
  label,
  ...props
}: ComponentProps<"button"> & { icon: IconName; label: string }) {
  return (
    <button
      type="button"
      className="icon-button"
      aria-label={label}
      title={label}
      {...props}
    >
      <Icon name={icon} />
    </button>
  );
}

export function Card({
  glass,
  className = "",
  ...props
}: ComponentProps<"section"> & { glass?: boolean }) {
  return (
    <section
      className={`card ${glass ? "card--glass" : ""} ${className}`}
      {...props}
    />
  );
}

export function Select({
  label,
  children,
  ...props
}: ComponentProps<"select"> & { label: string }) {
  return (
    <label className="field">
      <span>{label}</span>
      <select {...props}>{children}</select>
    </label>
  );
}

export function Badge({
  tone,
  children,
}: {
  tone: "ready" | "connecting" | "unavailable" | "error";
  children: ReactNode;
}) {
  return (
    <span className={`badge badge--${tone}`}>
      <span className="status-dot" aria-hidden="true" />
      {children}
    </span>
  );
}

export function Spinner() {
  return <span aria-hidden="true" className="spinner" />;
}

export function Skeleton({ label }: { label: string }) {
  return (
    <div className="skeleton" role="status" aria-label={label}>
      <span />
      <span />
    </div>
  );
}

export function ErrorState({ children }: { children: ReactNode }) {
  return (
    <div className="error-state" role="alert">
      <Icon name="alert" />
      <p>{children}</p>
    </div>
  );
}
