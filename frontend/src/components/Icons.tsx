interface IconProps {
  name: "upload" | "play" | "download" | "shield" | "info" | "chevron" | "refresh" | "code";
  size?: number;
}

const paths: Record<IconProps["name"], string> = {
  upload: "M12 16V4m0 0L8 8m4-4 4 4M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3",
  play: "M8 5l11 7-11 7V5z",
  download: "M12 4v12m0 0 4-4m-4 4-4-4M4 18h16",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3z",
  info: "M12 11v6m0-10h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z",
  chevron: "M9 18l6-6-6-6",
  refresh: "M20 11a8 8 0 1 0-2.3 6.7M20 4v7h-7",
  code: "M9 8l-5 4 5 4m6-8 5 4-5 4",
};

export function Icon({ name, size = 16 }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.6}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[name]} />
    </svg>
  );
}
