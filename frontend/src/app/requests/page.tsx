"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { fetchRequestDetail, postComment } from "@/lib/api";
import { setActiveCategory } from "@/lib/categorySelection";
import type { Attachment, RequestDetail } from "@/lib/types";
import { StatusBadge } from "@/components/StatusBadge";
import { MarkdownView } from "@/components/MarkdownView";
import { AttachmentUploader } from "@/components/AttachmentUploader";

function AttachmentGallery({
  attachments,
  highlightedId,
}: {
  attachments: Attachment[];
  highlightedId?: string;
}) {
  if (!attachments || attachments.length === 0) return null;
  return (
    <div className="pt-3 border-t border-slate-100 space-y-2">
      <div className="text-xs font-semibold text-slate-600">添付ファイル</div>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {attachments.map((att) => {
          const isImage = att.content_type.startsWith("image/");
          const isHighlighted = highlightedId === att.attachment_id;
          return (
            <div
              key={att.attachment_id}
              id={`attachment-${att.attachment_id}`}
              className={`border rounded-lg p-2.5 space-y-2 transition ${
                isHighlighted
                  ? "border-blue-500 ring-2 ring-blue-200 bg-blue-50/40"
                  : "border-slate-200 bg-slate-50"
              }`}
            >
              {isImage && att.download_url && (
                <a
                  href={att.download_url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img
                    src={att.download_url}
                    alt={att.filename}
                    className="max-h-48 rounded border border-slate-200 object-contain bg-white"
                  />
                </a>
              )}
              <div className="flex items-center justify-between text-xs">
                <span className="truncate font-medium text-slate-700">
                  📎 {att.filename}
                </span>
                {att.download_url && (
                  <a
                    href={att.download_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-blue-600 hover:underline shrink-0 ml-2"
                  >
                    開く
                  </a>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function RequestDetailContent() {
  const searchParams = useSearchParams();
  const requestId = searchParams.get("id") || "";

  const [detail, setDetail] = useState<RequestDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [highlightedAttachmentId, setHighlightedAttachmentId] = useState<string>("");

  const [commentBody, setCommentBody] = useState("");
  const [commentAttachments, setCommentAttachments] = useState<Attachment[]>([]);
  const [posting, setPosting] = useState(false);
  const [uploading, setUploading] = useState(false);

  const [refreshCount, setRefreshCount] = useState(0);
  const detailKey = JSON.stringify([requestId, refreshCount]);
  const [settledKey, setSettledKey] = useState<string | null>(null);
  const loading = Boolean(requestId) && settledKey !== detailKey;
  const refreshDetail = () => setRefreshCount((count) => count + 1);

  useEffect(() => {
    if (!requestId) return;
    let active = true;
    fetchRequestDetail(requestId)
      .then((data) => {
        if (!active) return;
        setDetail(data);
        setError(null);
        setActiveCategory(data.category_id);
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "要望詳細の取得に失敗しました");
      })
      .finally(() => {
        if (active) setSettledKey(detailKey);
      });
    return () => {
      active = false;
      setSettledKey(null);
    };
  }, [requestId, detailKey]);

  useEffect(() => {
    if (!detail || typeof window === "undefined") return;
    const syncAttachmentHighlight = () => {
      const hash = window.location.hash;
      if (!hash.startsWith("#attachment-")) {
        setHighlightedAttachmentId("");
        return;
      }

      const attId = hash.slice("#attachment-".length);
      setHighlightedAttachmentId(attId);
      document
        .getElementById(`attachment-${attId}`)
        ?.scrollIntoView({ behavior: "smooth", block: "center" });
    };

    syncAttachmentHighlight();
    window.addEventListener("hashchange", syncAttachmentHighlight);
    return () => window.removeEventListener("hashchange", syncAttachmentHighlight);
  }, [detail]);

  const handleCommentSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!detail) return;
    if (!commentBody.trim() && commentAttachments.length === 0) return;

    setPosting(true);
    setError(null);
    try {
      await postComment(detail.request_id, {
        body: commentBody,
        attachments: commentAttachments,
      });
      setCommentBody("");
      setCommentAttachments([]);
      refreshDetail();
    } catch (err) {
      setError(err instanceof Error ? err.message : "コメント投稿に失敗しました");
    } finally {
      setPosting(false);
    }
  };

  if (loading) {
    return (
      <div className="py-12 text-center text-sm text-slate-500">
        要望詳細を読み込み中...
      </div>
    );
  }

  if (!requestId || !detail) {
    return (
      <div className="max-w-3xl mx-auto space-y-4">
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-xs text-red-700">
          {requestId ? error || "要望が見つかりません。" : "要望IDが指定されていません。"}
        </div>
        <Link href="/" className="text-xs text-blue-600 hover:underline">
          ← 要望一覧へ戻る
        </Link>
      </div>
    );
  }

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div className="flex items-center justify-between">
        <Link href="/" className="text-xs text-slate-600 hover:underline">
          ← 要望一覧へ戻る
        </Link>
        <button
          type="button"
          onClick={refreshDetail}
          className="text-xs text-blue-600 hover:underline"
        >
          ↻ 最新状態に更新
        </button>
      </div>

      {/* 要望ヘッダ＆本文 */}
      <article className="bg-white rounded-xl border border-slate-200 p-6 space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <StatusBadge status={detail.status} label={detail.status_label} />
          <span className="text-xs px-2.5 py-0.5 rounded bg-slate-100 text-slate-700 font-medium">
            {detail.category_name}
          </span>
          {detail.milestone_title ? (
            <span className="text-xs px-2.5 py-0.5 rounded bg-indigo-50 text-indigo-700 font-medium">
              🎯 リリース予定: {detail.milestone_title}
              {detail.milestone_due_on ? ` (${detail.milestone_due_on})` : ""}
            </span>
          ) : (
            <span className="text-xs px-2.5 py-0.5 rounded bg-slate-50 text-slate-500 border border-slate-200">
              マイルストーン未定
            </span>
          )}
        </div>

        <h1 className="text-xl font-bold text-slate-900">{detail.title}</h1>

        {detail.is_closed && (
          <div
            className={`rounded-lg border px-4 py-2.5 text-xs font-medium ${
              detail.close_reason === "not_planned"
                ? "bg-slate-100 border-slate-300 text-slate-700"
                : "bg-emerald-50 border-emerald-200 text-emerald-800"
            }`}
          >
            {detail.close_reason === "not_planned"
              ? "⊘ この要望は「リリースなし」としてクローズ（完了）されました。"
              : "✓ この要望は対応・リリース完了としてクローズされました。"}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-4 text-xs text-slate-500 pb-3 border-b border-slate-100">
          <span>登録者: {detail.created_by_name}</span>
          <span>登録日時: {detail.created_at.slice(0, 16).replace("T", " ")}</span>
          <span>最終更新: {detail.updated_at.slice(0, 16).replace("T", " ")}</span>
        </div>

        <MarkdownView content={detail.customer_markdown} />
        <AttachmentGallery
          attachments={detail.attachments}
          highlightedId={highlightedAttachmentId}
        />
      </article>

      {/* コメントスレッド */}
      <section className="space-y-4">
        <h2 className="text-sm font-bold text-slate-800">
          やり取り・コメント ({detail.comments.length}件)
        </h2>

        {detail.comments.length === 0 ? (
          <div className="bg-white rounded-xl border border-slate-200 p-6 text-center text-xs text-slate-500">
            まだコメントはありません。追加のご連絡や質問があれば下記フォームから投稿できます。
          </div>
        ) : (
          <div className="space-y-3">
            {detail.comments.map((cmt) => {
              const isDev = cmt.author_type === "developer";
              return (
                <div
                  key={cmt.comment_id}
                  className={`rounded-xl border p-5 space-y-3 ${
                    isDev
                      ? "bg-emerald-50/40 border-emerald-200"
                      : "bg-white border-slate-200"
                  }`}
                >
                  <div className="flex items-center justify-between text-xs">
                    <div className="flex items-center gap-2">
                      <span
                        className={`px-2 py-0.5 rounded font-semibold ${
                          isDev
                            ? "bg-emerald-100 text-emerald-800"
                            : "bg-blue-50 text-blue-700"
                        }`}
                      >
                        {isDev ? "開発チーム" : "お客様"}
                      </span>
                      <span className="font-medium text-slate-800">
                        {cmt.author_name}
                      </span>
                    </div>
                    <span className="text-slate-400">
                      {cmt.created_at.slice(0, 16).replace("T", " ")}
                    </span>
                  </div>

                  <MarkdownView content={cmt.body} />
                  <AttachmentGallery
                    attachments={cmt.attachments}
                    highlightedId={highlightedAttachmentId}
                  />
                </div>
              );
            })}
          </div>
        )}

        {error && (
          <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">
            {error}
          </div>
        )}

        {/* コメント投稿フォーム */}
        <form
          onSubmit={handleCommentSubmit}
          className="bg-white rounded-xl border border-slate-200 p-5 space-y-4"
        >
          <h3 className="text-sm font-semibold text-slate-800">
            コメント・追加資料を投稿する
          </h3>
          <textarea
            rows={4}
            value={commentBody}
            onChange={(e) => setCommentBody(e.target.value)}
            placeholder="開発チームへのご連絡・補足事項・ご質問を入力してください..."
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
          />
          <AttachmentUploader
            attachments={commentAttachments}
            onChange={setCommentAttachments}
            onUploadingChange={setUploading}
          />
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={
                posting ||
                uploading ||
                (!commentBody.trim() && commentAttachments.length === 0)
              }
              className="px-5 py-2 rounded-lg bg-blue-600 text-white text-xs font-semibold hover:bg-blue-700 disabled:opacity-50"
            >
              {posting
                ? "送信中..."
                : uploading
                  ? "アップロード完了待ち..."
                  : "コメントを送信"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

export default function RequestDetailPage() {
  return (
    <Suspense
      fallback={
        <div className="py-12 text-center text-sm text-slate-500">
          読み込み中...
        </div>
      }
    >
      <RequestDetailContent />
    </Suspense>
  );
}
