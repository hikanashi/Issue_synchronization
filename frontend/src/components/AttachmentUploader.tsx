"use client";

import React, { useState } from "react";
import { uploadAttachmentFile } from "@/lib/api";
import type { Attachment } from "@/lib/types";

export function AttachmentUploader({
  attachments,
  onChange,
}: {
  attachments: Attachment[];
  onChange: (next: Attachment[]) => void;
}) {
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setError(null);
    setUploading(true);
    try {
      const uploaded: Attachment[] = [];
      for (const file of Array.from(files)) {
        const meta = await uploadAttachmentFile(file);
        uploaded.push(meta);
      }
      onChange([...attachments, ...uploaded]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "アップロードに失敗しました");
    } finally {
      setUploading(false);
    }
  };

  const removeAttachment = (id: string) => {
    onChange(attachments.filter((a) => a.attachment_id !== id));
  };

  return (
    <div className="space-y-2">
      <label className="flex flex-col items-center justify-center w-full px-4 py-5 border-2 border-dashed border-slate-300 rounded-lg cursor-pointer bg-slate-50 hover:bg-slate-100 transition">
        <span className="text-sm font-medium text-slate-700">
          {uploading
            ? "アップロード中..."
            : "クリックまたはドラッグ＆ドロップで画像・資料を添付"}
        </span>
        <span className="text-xs text-slate-500 mt-1">
          PNG, JPG, GIF, WebP, PDF, CSV, Excel, Word, ZIP（最大10MB）
        </span>
        <input
          type="file"
          multiple
          disabled={uploading}
          className="hidden"
          onChange={(e) => handleFiles(e.target.files)}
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
