"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import Link from "next/link";
import { fetchRequestDetail, postComment } from "@/lib/api";
import { setActiveCategory } from "@/lib/categorySelection";
import type { Attachment, RequestDetail } from "@/lib/types";
import { formatCalendarDate, formatDateTime } from "@/lib/format";
import { ErrorMessage, LoadingMessage, Spinner } from "@/components/Feedback";
import { Icon } from "@/components/Icon";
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
    <div className="space-y-2 border-t border-separator pt-4">
      <h3 className="text-subhead font-semibold">添付ファイル</h3>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {attachments.map((att) => {
          const isImage = att.content_type.startsWith("image/");
          const isHighlighted = highlightedId === att.attachment_id;
          return (
            <div
              key={att.attachment_id}
              id={`attachment-${att.attachment_id}`}
              className={`space-y-2 rounded-xl border-2 p-3 transition-colors ${
                isHighlighted
                  ? "border-accent bg-accent/10"
                  : "border-transparent bg-inset"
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
                    className="max-h-48 max-w-full rounded-lg object-contain"
                  />
                </a>
              )}
              <div className="flex items-center gap-2">
                <Icon name="attachment" className="h-4 w-4 text-label-secondary" />
                <span className="min-w-0 flex-1 break-all text-footnote">{att.filename}</span>
                {att.download_url && (
                  <a
                    href={att.download_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    aria-label={`${att.filename} を開く`}
                    className="btn btn-plain"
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

  const [loaded, setLoaded] = useState<{ requestId: string; detail: RequestDetail } | null>(
    null
  );
  const detail = loaded?.requestId === requestId ? loaded.detail : null;
  const [error, setError] = useState<string | null>(null);
  const [commentError, setCommentError] = useState<string | null>(null);
  const [commentSent, setCommentSent] = useState(false);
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
        setLoaded({ requestId, detail: data });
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
    setCommentError(null);
    setCommentSent(false);
    try {
      await postComment(detail.request_id, {
        body: commentBody,
        attachments: commentAttachments,
      });
      setCommentBody("");
      setCommentAttachments([]);
      setCommentSent(true);
      refreshDetail();
    } catch (err) {
      setCommentError(err instanceof Error ? err.message : "コメント投稿に失敗しました");
    } finally {
      setPosting(false);
    }
  };

  if (loading && !detail) {
    return <LoadingMessage>要望を読み込んでいます</LoadingMessage>;
  }

  const backLink = (
    <Link href="/" className="btn btn-plain -ml-2">
      <Icon name="back" />
      要望一覧
    </Link>
  );

  if (!requestId || !detail) {
    return (
      <div className="mx-auto max-w-4xl space-y-4">
        {backLink}
        <ErrorMessage onRetry={requestId ? refreshDetail : undefined}>
          {requestId ? error || "要望が見つかりません。" : "要望が指定されていません。"}
        </ErrorMessage>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6" aria-busy={loading}>
      <div className="flex items-center justify-between">
        {backLink}
        <button
          type="button"
          onClick={refreshDetail}
          disabled={loading}
          className="btn btn-plain"
        >
          {loading ? <Spinner /> : <Icon name="refresh" />}
          更新
        </button>
      </div>

      {error && <ErrorMessage onRetry={refreshDetail}>{error}</ErrorMessage>}

      <article className="card space-y-4 p-4 sm:p-6">
        <h1 className="break-words text-title">{detail.title}</h1>

        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-footnote text-label-secondary">
          <StatusBadge status={detail.status} label={detail.status_label} />
          <span>{detail.category_name}</span>
          <span className="inline-flex items-center gap-1">
            <Icon name="milestone" className="h-4 w-4" />
            {detail.milestone_title
              ? `リリース予定 ${detail.milestone_title}${
                  detail.milestone_due_on
                    ? `（${formatCalendarDate(detail.milestone_due_on)}）`
                    : ""
                }`
              : "マイルストーン未定"}
          </span>
        </div>

        {detail.is_closed && (
          <p className="flex items-start gap-2 rounded-xl bg-inset px-4 py-3 text-subhead">
            <Icon name={detail.close_reason === "not_planned" ? "slash" : "check"} />
            {detail.close_reason === "not_planned"
              ? "この要望は、リリースなしで完了しました。"
              : "この要望は、対応とリリースが完了しました。"}
          </p>
        )}

        <div className="flex flex-wrap gap-x-4 gap-y-1 border-b border-separator pb-4 text-footnote text-label-secondary">
          <span className="break-all">登録者 {detail.created_by_name}</span>
          <span>登録 {formatDateTime(detail.created_at)}</span>
          <span>更新 {formatDateTime(detail.updated_at)}</span>
        </div>

        <MarkdownView content={detail.customer_markdown} />
        <AttachmentGallery
          attachments={detail.attachments}
          highlightedId={highlightedAttachmentId}
        />
      </article>

      <section aria-labelledby="comments-heading" className="space-y-4">
        <h2 id="comments-heading" className="text-headline">
          コメント{" "}
          <span className="text-footnote font-normal text-label-secondary">
            {detail.comments.length}件
          </span>
        </h2>

        {detail.comments.length === 0 ? (
          <p className="card p-6 text-center text-subhead text-label-secondary">
            まだコメントはありません。追加の連絡や質問は、下の欄から送信できます。
          </p>
        ) : (
          <ul className="space-y-3">
            {detail.comments.map((cmt) => {
              const isDev = cmt.author_type === "developer";
              return (
                <li key={cmt.comment_id} className="card space-y-3 p-4 sm:p-5">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-footnote text-label-secondary">
                    <span
                      className={`rounded-full px-2.5 py-1 text-caption font-semibold ${
                        isDev ? "bg-accent/10 text-accent" : "bg-inset text-label"
                      }`}
                    >
                      {isDev ? "開発チーム" : "お客様"}
                    </span>
                    <span className="break-all text-label">{cmt.author_name}</span>
                    <span>{formatDateTime(cmt.created_at)}</span>
                  </div>

                  <MarkdownView content={cmt.body} />
                  <AttachmentGallery
                    attachments={cmt.attachments}
                    highlightedId={highlightedAttachmentId}
                  />
                </li>
              );
            })}
          </ul>
        )}

        <form onSubmit={handleCommentSubmit} className="card space-y-4 p-4 sm:p-5">
          <div>
            <label htmlFor="comment-body" className="mb-1 block text-subhead font-semibold">
              コメントを追加
            </label>
            <textarea
              id="comment-body"
              rows={4}
              value={commentBody}
              onChange={(e) => {
                setCommentBody(e.target.value);
                setCommentSent(false);
              }}
              placeholder="例：補足事項、追加の質問"
              className="field"
            />
          </div>
          <AttachmentUploader
            attachments={commentAttachments}
            onChange={setCommentAttachments}
            onUploadingChange={setUploading}
          />
          {commentError && <ErrorMessage>{commentError}</ErrorMessage>}
          <div className="flex flex-wrap items-center justify-end gap-3">
            <p role="status" className="text-subhead text-label-secondary">
              {commentSent && "コメントを送信しました。"}
            </p>
            <button
              type="submit"
              disabled={
                posting ||
                uploading ||
                (!commentBody.trim() && commentAttachments.length === 0)
              }
              className="btn btn-primary"
            >
              {(posting || uploading) && <Spinner />}
              {posting
                ? "送信しています"
                : uploading
                  ? "アップロードを待っています"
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
    <Suspense fallback={<LoadingMessage>要望を読み込んでいます</LoadingMessage>}>
      <RequestDetailContent />
    </Suspense>
  );
}
