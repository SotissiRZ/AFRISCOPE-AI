const PATHS = {
  overview: "M4 20V11M10 20V4M16 20v-6M21 20H3",
  assistant: "M4 5h16v11H11l-4.5 4V16H4zM8.5 10.5h7",
  documents: "M6 3h8l4 4v14H6zM14 3v4h4M9 12.5h6M9 16.5h6",
  reports: "M5 4h14v16H5zM8.5 12.5l2.5 2.5 4.5-5.5",
  accounts: "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7M2.5 20c0-3.6 2.9-5.8 6.5-5.8s6.5 2.2 6.5 5.8M16 4.5a3.5 3.5 0 0 1 0 6M18 14.7c2.1.8 3.5 2.6 3.5 5.3",
  logout: "M14 4h5v16h-5M10 8l-4 4 4 4M6 12h9",
  send: "M12 19V5M6 11l6-6 6 6",
  plus: "M12 5v14M5 12h14",
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({ name }: { name: IconName }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
      <path d={PATHS[name]} fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
