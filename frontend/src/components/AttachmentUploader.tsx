"use client";

import React, { useId, useRef, useState } from "react";
import { uploadAttachmentFile } from "@/lib/api";
import type { Attachment } from "@/lib/types";
import { ErrorMessage, Spinner } from "@/components/Feedback";
import { Icon } from "@/components/Icon";

export function AttachmentUploader({
  attachments,
  onChange,
  onUploadingChange,
}: {
  attachments: Attachment[];
  onChange: React.Dispatch<React.SetStateAction<Attachment[]>>;
  onUploadingChange?: (uploading: boolean) => void;
}) {
  const inputId = useId();
  const activeUploadsRef = useRef(0);
  const [uploading, setUploading] = useState(false);
  const [isDragging, setIsDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const updateUploadingCounter = (delta: number) => {
    activeUploadsRef.current = Math.max(0, activeUploadsRef.current + delta);
    const busy = activeUploadsRef.current > 0;
    setUploading(busy);
    onUploadingChange?.(busy);
  };

  const handleFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setError(null);
    updateUploadingCounter(1);
    try {
      const uploaded: Attachment[] = [];
      for (const file of Array.from(files)) {
        const meta = await uploadAttachmentFile(file);
        uploaded.push(meta);
      }
      if (uploaded.length > 0) {
        onChange((prev) => [...prev, ...uploaded]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "アップロードに失敗しました");
    } finally {
      updateUploadingCounter(-1);
    }
  };

  const handleDragOver = (e: React.DragEvent<HTMLLabelElement>) => {
    e.preventDefault();
    e.stopPropagation();
    if (!uploading) {
      setIsDragging(true);
    }
  };

  const handleDragLeave = (e: React.DragEvent<HTMLLabelElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
  };

  const handleDrop = (e: React.DragEvent<HTMLLabelElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragging(false);
    if (!uploading && e.dataTransfer?.files?.length) {
      void handleFiles(e.dataTransfer.files);
    }
  };

  const removeAttachment = (id: string) => {
    onChange((prev) => prev.filter((a) => a.attachment_id !== id));
  };

  return (
    <div className="space-y-2">
      <label
        htmlFor={inputId}
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        className={`flex w-full cursor-pointer flex-col items-center justify-center gap-1 rounded-xl border-2 border-dashed px-4 py-5 text-center transition-colors focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-accent ${
          isDragging
            ? "border-accent bg-accent/10"
            : "border-control-border bg-surface hover:bg-inset"
        }`}
      >
        <span className="inline-flex items-center gap-2 text-subhead font-semibold text-accent">
          {uploading ? <Spinner /> : <Icon name="attachment" />}
          {uploading ? "アップロードしています" : "ファイルを選択またはドロップ"}
        </span>
        <span className="text-footnote text-label-secondary">
          PNG, JPG, GIF, WebP, PDF, CSV, Excel, Word, ZIP（最大10MB）
        </span>
        <input
          id={inputId}
          type="file"
          multiple
          disabled={uploading}
          className="sr-only"
          onChange={(e) => {
            void handleFiles(e.target.files);
            e.target.value = "";
          }}
        />
      </label>

      {error && <ErrorMessage>{error}</ErrorMessage>}

      {attachments.length > 0 && (
        <ul className="divide-y divide-separator rounded-xl border border-separator bg-surface">
          {attachments.map((att) => (
            <li key={att.attachment_id} className="flex items-center gap-2 py-1 pl-3 pr-1">
              <Icon name="attachment" className="h-4 w-4 text-label-secondary" />
              <span className="min-w-0 flex-1 break-all text-subhead">
                {att.filename}{" "}
                <span className="whitespace-nowrap text-footnote text-label-secondary">
                  {Math.max(1, Math.round(att.size_bytes / 1024))} KB
                </span>
              </span>
              <button
                type="button"
                onClick={() => removeAttachment(att.attachment_id)}
                aria-label={`${att.filename} を削除`}
                className="btn btn-danger"
              >
                削除
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
