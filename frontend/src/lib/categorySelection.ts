/**
 * Shares the currently selected/viewed category ID across pages so clicking
 * "新規要望を登録" (including in the shared header) preselects that category.
 */

const ACTIVE_CATEGORY_KEY = "issue_sync_active_category";
const ACTIVE_CATEGORY_EVENT = "issue-sync-category-change";

export function getActiveCategory(): string {
  if (typeof window === "undefined") return "";
  try {
    return window.sessionStorage.getItem(ACTIVE_CATEGORY_KEY) || "";
  } catch {
    return "";
  }
}

export function setActiveCategory(categoryId: string): void {
  if (typeof window === "undefined") return;
  try {
    if (categoryId) {
      window.sessionStorage.setItem(ACTIVE_CATEGORY_KEY, categoryId);
    } else {
      window.sessionStorage.removeItem(ACTIVE_CATEGORY_KEY);
    }
  } catch {
    // ignore storage errors
  }
  window.dispatchEvent(new Event(ACTIVE_CATEGORY_EVENT));
}

export function subscribeActiveCategory(onChange: () => void): () => void {
  window.addEventListener(ACTIVE_CATEGORY_EVENT, onChange);
  return () => window.removeEventListener(ACTIVE_CATEGORY_EVENT, onChange);
}

export function buildNewRequestHref(categoryId?: string): string {
  const clean = (categoryId || "").trim();
  return clean ? `/new?category=${encodeURIComponent(clean)}` : "/new";
}
