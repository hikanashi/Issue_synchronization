"use client";

import React from "react";

const STATUS_STYLES: Record<string, string> = {
  open: "bg-blue-50 text-blue-700 border-blue-200",
  in_review: "bg-amber-50 text-amber-700 border-amber-200",
  planned: "bg-indigo-50 text-indigo-700 border-indigo-200",
  in_progress: "bg-purple-50 text-purple-700 border-purple-200",
  released: "bg-emerald-100 text-emerald-800 border-emerald-300 font-semibold",
  not_planned: "bg-slate-200 text-slate-700 border-slate-300 font-semibold",
  closed: "bg-emerald-100 text-emerald-800 border-emerald-300 font-semibold",
};

const STATUS_PREFIX: Record<string, string> = {
  released: "✓ ",
  not_planned: "⊘ ",
  closed: "✓ ",
};

export function StatusBadge({
  status,
  label,
}: {
  status: string;
  label: string;
}) {
  const cls =
    STATUS_STYLES[status] || "bg-slate-100 text-slate-700 border-slate-200";
  const prefix = STATUS_PREFIX[status] || "";
  return (
    <span
      className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium border ${cls}`}
    >
      {prefix}
      {label}
    </span>
  );
}
