const paths = {
  workspace: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  activity: "M2 12h5l3-7 4 14 3-7h5",
  database:
    "M20 6c0 2-3.6 3.5-8 3.5S4 8 4 6s3.6-3.5 8-3.5S20 4 20 6ZM4 6v12c0 2 3.6 3.5 8 3.5s8-1.5 8-3.5V6M4 12c0 2 3.6 3.5 8 3.5s8-1.5 8-3.5",
  spark:
    "M12 2c0 5-3 8-8 8 5 0 8 3 8 8 0-5 3-8 8-8-5 0-8-3-8-8ZM20 16v6m-3-3h6",
  schema: "M9 3h6v5H9z M3 16h6v5H3z M15 16h6v5h-6z M12 8v4M6 16v-4h12v4",
  reports: "M7 3h8l4 4v14H5V3h2Zm7 0v5h5M8 16h8M8 12h5",
  palette:
    "M21 12a9 9 0 1 0-9 9h1.7a2 2 0 0 0 1.4-3.4 1.5 1.5 0 0 1 1-2.6H18a3 3 0 0 0 3-3ZM7 11h.01M10 7h.01M15 7h.01M17 11h.01",
  sidebar: "M3 4h18v16H3z M9 4v16",
  right: "m9 6 6 6-6 6",
  arrow: "M4 12h15m-6-6 6 6-6 6",
  diagonal: "M6 18 18 6M8 6h10v10",
  refresh:
    "M20 7v5h-5M4 17v-5h5M5 10a7 7 0 0 1 12-4l3 5M4 13l3 5a7 7 0 0 0 12-4",
  alert: "M12 3 2 20h20L12 3Zm0 6v4m0 3h.01",
  check: "m5 12 4 4L19 6",
  close: "m6 6 12 12M18 6 6 18",
  theme: "M19 15A8 8 0 0 1 9 5a8.5 8.5 0 1 0 10 10ZM17 3v6m-3-3h6",
  layers: "m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5",
  screen: "M3 4h18v13H3z M12 17v4M8 21h8",
  settings: "M4 6h16M4 12h16M4 18h16M8 4v4m8 2v4m-6 2v4",
  search: "M16 16l4 4m-2-9a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z",
  lock: "M6 10h12v10H6z M8 10V7a4 4 0 0 1 8 0v3m-4 4v2",
  terminal: "M3 5h18v14H3z M7 9l3 3-3 3m6 0h4",
  file: "M6 3h8l4 4v14H6z m8 0v5h4M9 12h6m-6 4h6",
  server: "M4 4h16v6H4z m0 10h16v6H4z M8 7h.01M8 17h.01",
  network: "M12 5H5v7m14 0V5h-3M5 16v3h7m4 0h3v-3M9 9h6v6H9z",
} as const;

export type IconName = keyof typeof paths;

export function Icon({ name }: { name: IconName }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={paths[name]} />
    </svg>
  );
}

export function BrandMark() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 32 32"
      fill="none"
      className="brand-mark"
    >
      <path d="M16 16.1C12.9 14.4 9.3 13.1 6.3 15.8C3 18.6 3.9 22.8 7.4 23.1C11 23.5 14.1 19.8 16 16.1c2-3.6 4.6-7 8.1-7.2 3.7-.3 4.7 3.7 1.5 6.7-2.6 2.8-6.5 2.3-9.6.5Z" />
    </svg>
  );
}
