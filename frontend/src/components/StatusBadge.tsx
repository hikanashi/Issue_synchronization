import React from "react";
import { Icon, type IconName } from "@/components/Icon";

const RELEASED: [string, IconName] = ["bg-status-released/[0.12] text-status-released", "check"];
const NOT_PLANNED: [string, IconName] = [
  "bg-status-not-planned/[0.12] text-status-not-planned",
  "slash",
];

const STATUS_STYLES: Record<string, [string, IconName]> = {
  open: ["bg-status-open/[0.12] text-status-open", "circle"],
  in_review: ["bg-status-in-review/[0.12] text-status-in-review", "review"],
  planned: ["bg-status-planned/[0.12] text-status-planned", "calendar"],
  in_progress: ["bg-status-in-progress/[0.12] text-status-in-progress", "progress"],
  released: RELEASED,
  not_planned: NOT_PLANNED,
  closed: RELEASED,
};

export function StatusBadge({ status, label }: { status: string; label: string }) {
  const [colors, icon] = STATUS_STYLES[status] || [NOT_PLANNED[0], "circle"];
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-caption font-semibold ${colors}`}
    >
      <Icon name={icon} className="h-3.5 w-3.5" />
      {label}
    </span>
  );
}
