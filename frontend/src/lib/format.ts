const DATE_FORMAT = new Intl.DateTimeFormat("ja-JP", { dateStyle: "medium" });
const DATE_TIME_FORMAT = new Intl.DateTimeFormat("ja-JP", {
  dateStyle: "medium",
  timeStyle: "short",
});

function format(formatter: Intl.DateTimeFormat, value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : formatter.format(date);
}

/** Formats an API timestamp as a date in the user's time zone. */
export function formatDate(timestamp: string): string {
  return format(DATE_FORMAT, timestamp);
}

/** Formats an API timestamp as a date and time in the user's time zone. */
export function formatDateTime(timestamp: string): string {
  return format(DATE_TIME_FORMAT, timestamp);
}

/** Formats a calendar date (YYYY-MM-DD) without shifting it across time zones. */
export function formatCalendarDate(date: string): string {
  return format(DATE_FORMAT, `${date}T00:00:00`);
}
