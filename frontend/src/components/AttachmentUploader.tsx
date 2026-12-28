"use client";

import React, { useId, useRef, useState } from "react";
import { uploadAttachmentFile } from "@/lib/api";
import type { Attachment } from "@/lib/types";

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
        className={`flex flex-col items-center justify-center w-full px-4 py-5 border-2 border-dashed rounded-lg cursor-pointer transition focus-within:ring-2 focus-within:ring-blue-500 focus-within:border-blue-500 ${
          isDragging
            ? "border-blue-500 bg-blue-50"
            : "border-slate-300 bg-slate-50 hover:bg-slate-100"
        }`}
      >
        <span className="text-sm font-medium text-slate-700">
          {uploading
            ? "アップロード中..."
            : "クリックまたはドラッグ＆ドロップで画像・資料を添付"}
        </span>
        <span className="text-xs text-slate-500 mt-1">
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

      {error && <p className="text-xs text-red-600">{error}</p>}

      {attachments.length > 0 && (
        <ul className="divide-y divide-slate-200 border border-slate-200 rounded-lg bg-white">
          {attachments.map((att) => (
            <li
              key={att.attachment_id}
              className="flex items-center justify-between px-3 py-2 text-xs"
            >
              <span className="truncate font-medium text-slate-700">
                📎 {att.filename}{" "}
                <span className="text-slate-400">
                  ({Math.max(1, Math.round(att.size_bytes / 1024))} KB)
                </span>
              </span>
              <button
                type="button"
                onClick={() => removeAttachment(att.attachment_id)}
                className="text-red-600 hover:text-red-800 ml-3"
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
