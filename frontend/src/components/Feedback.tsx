import React from "react";
import { Icon } from "@/components/Icon";

export function Spinner() {
  return (
    <span
      aria-hidden="true"
      className="inline-block h-4 w-4 shrink-0 animate-spin rounded-full border-2 border-current border-t-transparent motion-reduce:animate-pulse"
    />
  );
}

export function LoadingMessage({ children }: { children: React.ReactNode }) {
  return (
    <div
      role="status"
      className="flex items-center justify-center gap-2 py-12 text-subhead text-label-secondary"
    >
      <Spinner />
      {children}
    </div>
  );
}

export function ErrorMessage({
  children,
  onRetry,
}: {
  children: React.ReactNode;
  onRetry?: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl bg-danger/[0.12] px-4 py-3 text-left text-subhead text-danger"
    >
      <Icon name="alert" />
      <span className="min-w-0 flex-1 break-words">{children}</span>
      {onRetry && (
        <button type="button" onClick={onRetry} className="btn bg-surface text-accent hover:bg-inset">
          再試行
        </button>
      )}
    </div>
  );
}
