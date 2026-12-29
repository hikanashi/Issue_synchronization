"use client";

import React, { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { fetchCategories, fetchMilestones, fetchRequests } from "@/lib/api";
import { buildNewRequestHref, setActiveCategory } from "@/lib/categorySelection";
import type { CategorySchema, Milestone, RequestSummary } from "@/lib/types";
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

  const [loading, setLoading] = useState(true);
  const [categoryError, setCategoryError] = useState<string | null>(null);
  const [requestError, setRequestError] = useState<string | null>(null);
  const [milestoneError, setMilestoneError] = useState<string | null>(null);
  const requestSeqRef = useRef(0);
  const milestoneSeqRef = useRef(0);
  const activeRequestAbortRef = useRef<AbortController | null>(null);
  const activeMilestoneAbortRef = useRef<AbortController | null>(null);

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

  const loadRequests = useCallback(async () => {
    activeRequestAbortRef.current?.abort();
    const controller = new AbortController();
    activeRequestAbortRef.current = controller;
    const seq = ++requestSeqRef.current;

    setLoading(true);
    setRequestError(null);
    try {
      const items = await fetchRequests(
        {
          category_id: selectedCategory || undefined,
          milestone: selectedMilestone || undefined,
          status: selectedStatus || undefined,
          q: debouncedSearchQuery || undefined,
        },
        controller.signal
      );
      if (seq !== requestSeqRef.current) return;
      setRequests(items);
    } catch (err) {
      if (
        controller.signal.aborted ||
        seq !== requestSeqRef.current
      ) {
        return;
      }
      setRequestError(
        err instanceof Error ? err.message : "要望一覧の取得に失敗しました"
      );
    } finally {
      if (seq === requestSeqRef.current) {
        setLoading(false);
      }
    }
  }, [selectedCategory, selectedMilestone, selectedStatus, debouncedSearchQuery]);

  const loadMilestones = useCallback(async () => {
    activeMilestoneAbortRef.current?.abort();
    const controller = new AbortController();
    activeMilestoneAbortRef.current = controller;
    const seq = ++milestoneSeqRef.current;
    try {
      const items = await fetchMilestones(controller.signal);
      if (seq !== milestoneSeqRef.current) return;
      setMilestones(items);
      setMilestoneError(null);
      setSelectedMilestone((current) =>
        current &&
        current !== "unassigned" &&
        !items.some((m) => String(m.milestone_id) === current)
          ? ""
          : current
      );
    } catch (err) {
      if (
        controller.signal.aborted ||
        seq !== milestoneSeqRef.current
      ) {
        return;
      }
      setMilestoneError(
        err instanceof Error ? err.message : "マイルストーン一覧の取得に失敗しました"
      );
    }
  }, []);

  useEffect(() => {
    void loadRequests();
    return () => {
      activeRequestAbortRef.current?.abort();
    };
  }, [loadRequests]);

  useEffect(() => {
    void loadMilestones();
    return () => {
      activeMilestoneAbortRef.current?.abort();
    };
  }, [loadMilestones]);

  useEffect(() => {
    const timeout = window.setTimeout(
      () => setDebouncedSearchQuery(searchQuery.trim()),
      250
    );
    return () => window.clearTimeout(timeout);
  }, [searchQuery]);

  const refreshData = useCallback(() => {
    void loadRequests();
    void loadMilestones();
  }, [loadRequests, loadMilestones]);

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
        title: `🎯 ${m.title}`,
        subtitle: m.due_on ? `リリース予定日: ${m.due_on}` : m.description,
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

  return (
    <div className="space-y-6">
      {/* リリースマイルストーン概要バー */}
      {milestones.length > 0 && (
        <section className="space-y-2">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-slate-800">
              リリースマイルストーン
            </h2>
            {selectedMilestone && (
              <button
                type="button"
                onClick={() => setSelectedMilestone("")}
                className="text-xs text-blue-600 hover:underline"
              >
                マイルストーン絞込を解除
              </button>
            )}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3">
            {milestones.map((ms) => {
              const active = selectedMilestone === String(ms.milestone_id);
              return (
                <button
                  key={ms.milestone_id}
                  type="button"
                  onClick={() =>
                    setSelectedMilestone(active ? "" : String(ms.milestone_id))
                  }
                  className={`text-left p-3.5 rounded-xl border transition ${
                    active
                      ? "bg-blue-50 border-blue-400 ring-1 ring-blue-400"
                      : "bg-white border-slate-200 hover:border-slate-300"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-slate-900 truncate">
                      🎯 {ms.title}
                    </span>
                    <span
                      className={`text-[11px] px-2 py-0.5 rounded-full ${
                        ms.state === "closed"
                          ? "bg-emerald-50 text-emerald-700"
                          : "bg-blue-50 text-blue-700"
                      }`}
                    >
                      {ms.state === "closed" ? "リリース済" : "進行中"}
                    </span>
                  </div>
                  {ms.due_on && (
                    <p className="text-xs text-slate-500 mt-1">
                      予定日: {ms.due_on}
                    </p>
                  )}
                  {ms.description && (
                    <p className="text-xs text-slate-600 mt-1 line-clamp-1">
                      {ms.description}
                    </p>
                  )}
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* カテゴリタブ＆フィルタバー */}
      <section className="bg-white rounded-xl border border-slate-200 p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setSelectedCategory("")}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                selectedCategory === ""
                  ? "bg-slate-900 text-white"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              すべてのカテゴリ
            </button>
            {categories.map((cat) => (
              <button
                key={cat.id}
                type="button"
                onClick={() => setSelectedCategory(cat.id)}
                className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${
                  selectedCategory === cat.id
                    ? "bg-slate-900 text-white"
                    : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                }`}
              >
                {cat.name}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={refreshData}
            className="text-xs text-blue-600 hover:underline shrink-0"
          >
            ↻ 最新状態に更新
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-semibold text-slate-500 mr-1">
            対応状況:
          </span>
          {[
            { value: "", label: "すべて" },
            { value: "active", label: "対応中（未完了）" },
            { value: "released", label: "✓ 完了（対応・リリース済）" },
            { value: "not_planned", label: "⊘ 完了（リリースなし）" },
            { value: "closed_all", label: "完了すべて" },
          ].map((opt) => {
            const active = selectedStatus === opt.value;
            let activeCls = "bg-slate-800 text-white border-slate-800";
            if (opt.value === "released") {
              activeCls = "bg-emerald-700 text-white border-emerald-700";
            } else if (opt.value === "not_planned") {
              activeCls = "bg-slate-600 text-white border-slate-600";
            }
            return (
              <button
                key={opt.value || "all"}
                type="button"
                onClick={() => setSelectedStatus(opt.value)}
                className={`px-2.5 py-1 rounded-full text-xs font-medium border transition ${
                  active
                    ? activeCls
                    : "bg-white text-slate-700 border-slate-300 hover:bg-slate-50"
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
          <input
            type="search"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="キーワードで検索..."
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
          />

          <select
            value={selectedMilestone}
            onChange={(e) => setSelectedMilestone(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs bg-white"
          >
            <option value="">マイルストーン：すべて</option>
            <option value="unassigned">マイルストーン未割当</option>
            {milestones.map((m) => (
              <option key={m.milestone_id} value={String(m.milestone_id)}>
                {m.title}
              </option>
            ))}
          </select>

          <select
            value={selectedStatus}
            onChange={(e) => setSelectedStatus(e.target.value)}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs bg-white"
          >
            <option value="">ステータス：すべて</option>
            <option value="active">対応中（未完了すべて）</option>
            <option value="open">受付済</option>
            <option value="in_review">検討中</option>
            <option value="planned">対応予定</option>
            <option value="in_progress">開発中</option>
            <option value="closed_all">完了すべて（リリース済＋リリースなし）</option>
            <option value="released">完了（対応・リリース済）</option>
            <option value="not_planned">完了（リリースなし）</option>
          </select>

          <select
            value={groupBy}
            onChange={(e) =>
              setGroupBy(e.target.value as "none" | "milestone" | "category")
            }
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs bg-white"
          >
            <option value="none">表示形式：新着順一覧</option>
            <option value="milestone">表示形式：マイルストーン別</option>
            <option value="category">表示形式：カテゴリ別</option>
          </select>
        </div>
      </section>

      {categoryError && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700">
          {categoryError}
        </div>
      )}
      {requestError && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700">
          {requestError}
        </div>
      )}
      {milestoneError && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700">
          {milestoneError}
        </div>
      )}

      {/* 要望リスト */}
      {loading ? (
        <div className="text-center py-12 text-sm text-slate-500">
          要望データを読み込み中...
        </div>
      ) : requests.length === 0 ? (
        <div className="bg-white rounded-xl border border-slate-200 p-12 text-center space-y-3">
          <p className="text-sm text-slate-600">
            条件に一致する要望はありません。
          </p>
          <Link
            href={buildNewRequestHref(selectedCategory)}
            className="inline-block px-4 py-2 rounded-lg bg-blue-600 text-white text-xs font-medium hover:bg-blue-700"
          >
            ＋ 新しい要望を登録する
          </Link>
        </div>
      ) : (
        <div className="space-y-6">
          {groupedRequests.map((group) => (
            <div key={group.key} className="space-y-2">
              {groupBy !== "none" && (
                <div className="px-1">
                  <h3 className="text-sm font-bold text-slate-900">
                    {group.title}{" "}
                    <span className="text-xs font-normal text-slate-500">
                      ({group.items.length}件)
                    </span>
                  </h3>
                  {group.subtitle && (
                    <p className="text-xs text-slate-500">{group.subtitle}</p>
                  )}
                </div>
              )}

              <div className="bg-white rounded-xl border border-slate-200 divide-y divide-slate-100">
                {group.items.map((req) => {
                  const rowAccent =
                    req.status === "released"
                      ? "border-l-4 border-l-emerald-500 bg-emerald-50/20"
                      : req.status === "not_planned"
                        ? "border-l-4 border-l-slate-400 bg-slate-50/70"
                        : "";
                  return (
                    <Link
                      key={req.request_id}
                      href={`/requests?id=${encodeURIComponent(req.request_id)}`}
                      className={`block p-4 hover:bg-slate-50 transition ${rowAccent}`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <StatusBadge
                            status={req.status}
                            label={req.status_label}
                          />
                          <span className="text-xs px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-medium">
                            {req.category_name}
                          </span>
                          {req.milestone_title && (
                            <span className="text-xs px-2 py-0.5 rounded bg-indigo-50 text-indigo-700">
                              🎯 {req.milestone_title}
                              {req.milestone_due_on
                                ? ` (${req.milestone_due_on})`
                                : ""}
                            </span>
                          )}
                        </div>
                        <span className="text-xs text-slate-400">
                          更新: {req.updated_at.slice(0, 10)}
                        </span>
                      </div>

                      <h4 className="text-sm font-semibold text-slate-900 mt-2">
                        {req.title}
                      </h4>

                      <div className="flex items-center gap-4 mt-2 text-xs text-slate-500">
                        <span>登録者: {req.created_by_name}</span>
                        <span>💬 コメント {req.comment_count}件</span>
                        {req.attachment_count > 0 && (
                          <span>📎 添付 {req.attachment_count}件</span>
                        )}
                      </div>
                    </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function RequestListPage() {
  return (
    <Suspense
      fallback={
        <div className="py-12 text-center text-sm text-slate-500">
          要望データを読み込み中...
        </div>
      }
    >
      <RequestListContent />
    </Suspense>
  );
}
