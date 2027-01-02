"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { fetchCategories, fetchMilestones, fetchRequests } from "@/lib/api";
import { buildNewRequestHref, setActiveCategory } from "@/lib/categorySelection";
import type { CategorySchema, Milestone, RequestSummary } from "@/lib/types";
import { formatCalendarDate, formatDate } from "@/lib/format";
import { ErrorMessage, LoadingMessage, Spinner } from "@/components/Feedback";
import { Icon } from "@/components/Icon";
import { StatusBadge } from "@/components/StatusBadge";

function RequestListContent() {
  const searchParams = useSearchParams();
  const [categories, setCategories] = useState<CategorySchema[]>([]);
  const [milestones, setMilestones] = useState<Milestone[]>([]);
  const [requests, setRequests] = useState<RequestSummary[]>([]);

  const [selectedCategory, setSelectedCategory] = useState<string>(
    () => searchParams.get("category") || ""
  );
  const [selectedMilestone, setSelectedMilestone] = useState<string>("");
  const [selectedStatus, setSelectedStatus] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [debouncedSearchQuery, setDebouncedSearchQuery] = useState<string>("");
  const [groupBy, setGroupBy] = useState<"none" | "milestone" | "category">("none");

  const [categoryError, setCategoryError] = useState<string | null>(null);
  const [milestoneError, setMilestoneError] = useState<string | null>(null);

  const [refreshCount, setRefreshCount] = useState(0);
  const filterKey = JSON.stringify([
    selectedCategory,
    selectedMilestone,
    selectedStatus,
    debouncedSearchQuery,
  ]);
  const requestKey = `${filterKey}:${refreshCount}`;
  const [loadedFilterKey, setLoadedFilterKey] = useState<string | null>(null);
  const [settledRequest, setSettledRequest] = useState<{
    key: string;
    error: string | null;
  } | null>(null);
  const loading = settledRequest?.key !== requestKey;
  const requestError = loading ? null : settledRequest.error;

  useEffect(() => {
    setActiveCategory(selectedCategory);
  }, [selectedCategory]);

  useEffect(() => {
    fetchCategories()
      .then((cats) => {
        setCategories(cats);
        setCategoryError(null);
      })
      .catch((err) => {
        setCategoryError(
          err instanceof Error ? err.message : "マスタ情報の取得に失敗しました"
        );
      });
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    fetchRequests(
      {
        category_id: selectedCategory || undefined,
        milestone: selectedMilestone || undefined,
        status: selectedStatus || undefined,
        q: debouncedSearchQuery || undefined,
      },
      controller.signal
    )
      .then((items) => {
        if (controller.signal.aborted) return;
        setRequests(items);
        setLoadedFilterKey(filterKey);
        setSettledRequest({ key: requestKey, error: null });
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setSettledRequest({
          key: requestKey,
          error: err instanceof Error ? err.message : "要望一覧の取得に失敗しました",
        });
      });
    return () => {
      controller.abort();
      setSettledRequest(null);
    };
  }, [selectedCategory, selectedMilestone, selectedStatus, debouncedSearchQuery, filterKey, requestKey]);

  useEffect(() => {
    const controller = new AbortController();
    fetchMilestones(controller.signal)
      .then((items) => {
        if (controller.signal.aborted) return;
        setMilestones(items);
        setMilestoneError(null);
        setSelectedMilestone((current) =>
          current &&
          current !== "unassigned" &&
          !items.some((m) => String(m.milestone_id) === current)
            ? ""
            : current
        );
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setMilestoneError(
          err instanceof Error ? err.message : "マイルストーン一覧の取得に失敗しました"
        );
      });
    return () => controller.abort();
  }, [refreshCount]);

  useEffect(() => {
    const timeout = window.setTimeout(
      () => setDebouncedSearchQuery(searchQuery.trim()),
      250
    );
    return () => window.clearTimeout(timeout);
  }, [searchQuery]);

  const refreshData = useCallback(() => setRefreshCount((count) => count + 1), []);

  useEffect(() => {
    const handleRefresh = () => {
      if (document.visibilityState === "visible") {
        refreshData();
      }
    };
    window.addEventListener("focus", handleRefresh);
    document.addEventListener("visibilitychange", handleRefresh);
    return () => {
      window.removeEventListener("focus", handleRefresh);
      document.removeEventListener("visibilitychange", handleRefresh);
    };
  }, [refreshData]);

  const groupedRequests = useMemo(() => {
    if (groupBy === "none") {
      return [{ key: "all", title: "要望一覧", subtitle: "", items: requests }];
    }
    if (groupBy === "category") {
      const map = new Map<string, RequestSummary[]>();
      for (const r of requests) {
        const list = map.get(r.category_id) || [];
        list.push(r);
        map.set(r.category_id, list);
      }
      return categories
        .map((c) => ({
          key: c.id,
          title: c.name,
          subtitle: c.description,
          items: map.get(c.id) || [],
        }))
        .filter((g) => g.items.length > 0);
    }
    // groupBy === "milestone"
    const msMap = new Map<string, RequestSummary[]>();
    for (const r of requests) {
      const k = r.milestone_id !== null ? String(r.milestone_id) : "unassigned";
      const list = msMap.get(k) || [];
      list.push(r);
      msMap.set(k, list);
    }
    const groups = milestones
      .map((m) => ({
        key: String(m.milestone_id),
        title: m.title,
        subtitle: m.due_on ? `リリース予定日: ${formatCalendarDate(m.due_on)}` : m.description,
        items: msMap.get(String(m.milestone_id)) || [],
      }))
      .filter((g) => g.items.length > 0);

    const unassigned = msMap.get("unassigned") || [];
    if (unassigned.length > 0) {
      groups.push({
        key: "unassigned",
        title: "マイルストーン未割当",
        subtitle: "リリース時期を調整中の要望",
        items: unassigned,
      });
    }
    return groups;
  }, [groupBy, requests, categories, milestones]);

  const filtered = Boolean(
    selectedCategory || selectedMilestone || selectedStatus || debouncedSearchQuery
  );
  const clearFilters = () => {
    setSelectedCategory("");
    setSelectedMilestone("");
    setSelectedStatus("");
    setSearchQuery("");
    setDebouncedSearchQuery("");
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-title">要望一覧</h1>
        <button type="button" onClick={refreshData} className="btn btn-plain">
          <Icon name="refresh" />
          更新
        </button>
      </div>

      {milestones.length > 0 && (
        <section aria-labelledby="milestones-heading" className="space-y-2">
          <h2 id="milestones-heading" className="text-headline">
            リリースマイルストーン
          </h2>
          <div className="-mx-4 flex gap-3 overflow-x-auto px-4 py-1 sm:mx-0 sm:grid sm:grid-cols-2 sm:overflow-visible sm:px-0 md:grid-cols-3">
            {milestones.map((ms) => {
              const active = selectedMilestone === String(ms.milestone_id);
              return (
                <button
                  key={ms.milestone_id}
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    setSelectedMilestone(active ? "" : String(ms.milestone_id))
                  }
                  className={`card flex w-64 shrink-0 flex-col items-start gap-1 border-2 p-4 text-left transition-colors sm:w-auto ${
                    active ? "border-accent" : "border-transparent hover:border-separator"
                  }`}
                >
                  <span className="flex w-full items-start gap-2 text-subhead font-semibold">
                    <Icon
                      name={active ? "check" : "milestone"}
                      className="mt-0.5 h-4 w-4 text-accent"
                    />
                    <span className="min-w-0 break-words">{ms.title}</span>
                  </span>
                  <span className="text-footnote text-label-secondary">
                    {ms.state === "closed" ? "リリース済" : "進行中"}
                    {ms.due_on && ` ・ 予定日 ${formatCalendarDate(ms.due_on)}`}
                  </span>
                  {ms.description && (
                    <span className="line-clamp-2 text-footnote text-label-secondary">
                      {ms.description}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
        </section>
      )}

      <section aria-label="検索と絞り込み" className="card space-y-4 p-4">
        <div className="relative">
          <Icon
            name="search"
            className="pointer-events-none absolute left-3 top-1/2 h-5 w-5 -translate-y-1/2 text-label-secondary"
          />
          <input
            type="search"
            aria-label="要望を検索"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="件名や内容で検索"
            className="field pl-10"
          />
        </div>

        <div role="group" aria-label="カテゴリ" className="flex flex-wrap gap-2">
          {[{ id: "", name: "すべて" }, ...categories].map((cat) => {
            const active = selectedCategory === cat.id;
            return (
              <button
                key={cat.id}
                type="button"
                aria-pressed={active}
                onClick={() => setSelectedCategory(cat.id)}
                className={`btn ${
                  active ? "bg-accent/10 text-accent" : "bg-inset text-label hover:bg-separator"
                }`}
              >
                {active && <Icon name="check" className="h-4 w-4" />}
                {cat.name}
              </button>
            );
          })}
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <label className="space-y-1 text-footnote text-label-secondary">
            <span>対応状況</span>
            <select
              value={selectedStatus}
              onChange={(e) => setSelectedStatus(e.target.value)}
              className="field"
            >
              <option value="">すべて</option>
              <optgroup label="対応中">
                <option value="active">対応中すべて</option>
                <option value="open">受付済</option>
                <option value="in_review">検討中</option>
                <option value="planned">対応予定</option>
                <option value="in_progress">開発中</option>
              </optgroup>
              <optgroup label="完了">
                <option value="closed_all">完了すべて</option>
                <option value="released">完了（リリース済）</option>
                <option value="not_planned">完了（リリースなし）</option>
              </optgroup>
            </select>
          </label>

          <label className="space-y-1 text-footnote text-label-secondary">
            <span>マイルストーン</span>
            <select
              value={selectedMilestone}
              onChange={(e) => setSelectedMilestone(e.target.value)}
              className="field"
            >
              <option value="">すべて</option>
              <option value="unassigned">未割当</option>
              {milestones.map((m) => (
                <option key={m.milestone_id} value={String(m.milestone_id)}>
                  {m.title}
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-1 text-footnote text-label-secondary">
            <span>表示形式</span>
            <select
              value={groupBy}
              onChange={(e) =>
                setGroupBy(e.target.value as "none" | "milestone" | "category")
              }
              className="field"
            >
              <option value="none">新着順</option>
              <option value="milestone">マイルストーン別</option>
              <option value="category">カテゴリ別</option>
            </select>
          </label>
        </div>
      </section>

      {categoryError && <ErrorMessage>{categoryError}</ErrorMessage>}
      {milestoneError && (
        <ErrorMessage onRetry={refreshData}>{milestoneError}</ErrorMessage>
      )}

      {requestError && (
        <ErrorMessage onRetry={refreshData}>{requestError}</ErrorMessage>
      )}

      {requestError && (requests.length === 0 || loadedFilterKey !== filterKey) ? null : loading && requests.length === 0 ? (
        <LoadingMessage>要望を読み込んでいます</LoadingMessage>
      ) : requests.length === 0 ? (
        <div className="card space-y-4 p-8 text-center">
          <p className="text-body text-label-secondary">
            {filtered ? "条件に一致する要望はありません。" : "まだ要望はありません。"}
          </p>
          {filtered ? (
            <button type="button" onClick={clearFilters} className="btn btn-secondary">
              条件をクリア
            </button>
          ) : (
            <Link
              href={buildNewRequestHref(selectedCategory)}
              className="btn btn-secondary"
            >
              <Icon name="plus" />
              要望を登録
            </Link>
          )}
        </div>
      ) : (
        <div className="space-y-3" aria-busy={loading}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p
              role="status"
              className="flex items-center gap-2 text-subhead text-label-secondary"
            >
              {loading ? (
                <>
                  <Spinner />
                  更新しています
                </>
              ) : (
                `${requests.length}件`
              )}
            </p>
            {filtered && (
              <button type="button" onClick={clearFilters} className="btn btn-plain">
                条件をクリア
              </button>
            )}
          </div>
          {groupedRequests.map((group) => (
            <section key={group.key} className="space-y-2 pb-3">
              <div className={groupBy === "none" ? "sr-only" : "px-1"}>
                <h2 className="text-headline">
                  {group.title}{" "}
                  <span className="text-footnote font-normal text-label-secondary">
                    {group.items.length}件
                  </span>
                </h2>
                {group.subtitle && (
                  <p className="text-footnote text-label-secondary">{group.subtitle}</p>
                )}
              </div>

              <ul className="card divide-y divide-separator overflow-hidden">
                {group.items.map((req) => (
                  <li key={req.request_id}>
                    <Link
                      href={`/requests?id=${encodeURIComponent(req.request_id)}`}
                      className="flex items-center gap-3 p-4 transition-colors hover:bg-inset focus-visible:-outline-offset-2 active:bg-inset"
                    >
                      <div className="min-w-0 flex-1 space-y-2">
                        <h3 className="break-words text-headline">{req.title}</h3>
                        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-footnote text-label-secondary">
                          <StatusBadge status={req.status} label={req.status_label} />
                          <span>{req.category_name}</span>
                          {req.milestone_title && (
                            <span className="inline-flex items-center gap-1">
                              <Icon name="milestone" className="h-4 w-4" />
                              {req.milestone_title}
                              {req.milestone_due_on &&
                                `（${formatCalendarDate(req.milestone_due_on)}）`}
                            </span>
                          )}
                        </div>
                        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-footnote text-label-secondary">
                          <span>更新 {formatDate(req.updated_at)}</span>
                          <span className="break-all">登録者 {req.created_by_name}</span>
                          <span className="inline-flex items-center gap-1">
                            <Icon name="comment" className="h-4 w-4" />
                            コメント {req.comment_count}件
                          </span>
                          {req.attachment_count > 0 && (
                            <span className="inline-flex items-center gap-1">
                              <Icon name="attachment" className="h-4 w-4" />
                              添付 {req.attachment_count}件
                            </span>
                          )}
                        </div>
                      </div>
                      <Icon name="forward" className="h-4 w-4 text-label-secondary" />
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}

export default function RequestListPage() {
  return (
    <Suspense fallback={<LoadingMessage>要望を読み込んでいます</LoadingMessage>}>
      <RequestListContent />
    </Suspense>
  );
}
