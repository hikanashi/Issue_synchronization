import React from "react";

const PATHS = {
  plus: "M12 5v14M5 12h14",
  refresh: "M20 11a8 8 0 1 0-.6 4M20 4v7h-7",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14ZM20 20l-4-4",
  back: "M15 5l-7 7 7 7",
  forward: "M9 5l7 7-7 7",
  milestone: "M6 21V4M6 5h11l-2.5 4L17 13H6",
  check: "M5 12.5l4.5 4.5L19 7.5",
  slash: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM6 18L18 6",
  circle: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Z",
  review: "M12 21H6V3h12v6M17 18a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM21 21l-2-2",
  calendar: "M4 6h16v14H4zM4 10h16M8 3v4M16 3v4",
  progress: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM12 7v5l3 2",
  comment: "M4 5h16v11H10l-5 4v-4H4z",
  attachment: "M19 11l-7.5 7.5a4.5 4.5 0 0 1-6.4-6.4L13 4.3a3 3 0 0 1 4.2 4.2L9.5 16.2a1.5 1.5 0 0 1-2.1-2.1L14 7.5",
  alert: "M12 4l9 16H3zM12 10v4M12 17v.5",
  checkbox: "M5 4h14v16H5zM8.5 12l2.5 2.5 4.5-5",
  checkboxEmpty: "M5 4h14v16H5z",
} as const;

export type IconName = keyof typeof PATHS;

export function Icon({
  name,
  className = "h-5 w-5",
}: {
  name: IconName;
  className?: string;
}) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={`shrink-0 ${className}`}
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
