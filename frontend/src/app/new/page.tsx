"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { createRequest, fetchCategories } from "@/lib/api";
import { getActiveCategory, setActiveCategory } from "@/lib/categorySelection";
import type { Attachment, CategorySchema, FormFieldSchema } from "@/lib/types";
import { AttachmentUploader } from "@/components/AttachmentUploader";

function NewRequestContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const queryCategory = searchParams.get("category") || "";
  const [categories, setCategories] = useState<CategorySchema[]>([]);
  const [selectedCategoryId, setSelectedCategoryId] = useState<string>("");
  const [appliedQueryCategory, setAppliedQueryCategory] = useState(queryCategory);
  const [title, setTitle] = useState("");
  const [answers, setAnswers] = useState<Record<string, unknown>>({});
  const [attachments, setAttachments] = useState<Attachment[]>([]);

  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    fetchCategories()
      .then((cats) => {
        if (!active) return;
        setCategories(cats);
        if (cats.length > 0) {
          const preferred = queryCategory || getActiveCategory();
          const matched = cats.find((c) => c.id === preferred);
          setSelectedCategoryId(matched ? matched.id : cats[0].id);
        }
      })
      .catch((err) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "カテゴリ定義の読み込みに失敗しました");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  if (categories.length > 0 && queryCategory !== appliedQueryCategory) {
    setAppliedQueryCategory(queryCategory);
    if (
      queryCategory !== selectedCategoryId &&
      categories.some((c) => c.id === queryCategory)
    ) {
      setSelectedCategoryId(queryCategory);
      setAnswers({});
      setError(null);
    }
  }

  const currentCategory = categories.find((c) => c.id === selectedCategoryId);

  const handleCategorySelect = (catId: string) => {
    setSelectedCategoryId(catId);
    setActiveCategory(catId);
    setAnswers({});
    setError(null);
  };

  const updateAnswer = (fieldId: string, value: unknown) => {
    setAnswers((prev) => ({ ...prev, [fieldId]: value }));
  };

  const toggleCheckboxOption = (fieldId: string, option: string) => {
    const current = Array.isArray(answers[fieldId])
      ? (answers[fieldId] as string[])
      : [];
    const next = current.includes(option)
      ? current.filter((o) => o !== option)
      : [...current, option];
    updateAnswer(fieldId, next);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentCategory) return;
    setError(null);
    setSubmitting(true);
    try {
      const created = await createRequest({
        title: title.trim(),
        category_id: currentCategory.id,
        answers,
        attachments,
      });
      router.push(`/requests?id=${encodeURIComponent(created.request_id)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "要望の送信に失敗しました");
      setSubmitting(false);
    }
  };

  const renderFieldInput = (field: FormFieldSchema, inputId: string) => {
    const val = answers[field.id];

    if (field.type === "textarea") {
      return (
        <textarea
          id={inputId}
          rows={4}
          required={field.required}
          value={typeof val === "string" ? val : ""}
          placeholder={field.placeholder}
          onChange={(e) => updateAnswer(field.id, e.target.value)}
          className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
        />
      );
    }

    if (field.type === "select") {
      return (
        <select
          id={inputId}
          required={field.required}
          value={typeof val === "string" ? val : ""}
          onChange={(e) => updateAnswer(field.id, e.target.value)}
          className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm bg-white focus:border-blue-500 focus:outline-none"
        >
          <option value="">選択してください</option>
          {field.options.map((opt) => (
            <option key={opt} value={opt}>
              {opt}
            </option>
          ))}
        </select>
      );
    }

    if (field.type === "checkboxes") {
      const selected = Array.isArray(val) ? (val as string[]) : [];
      return (
        <div className="space-y-1.5 pt-1">
          {field.options.map((opt, idx) => (
            <label
              key={opt}
              htmlFor={`${inputId}-${idx}`}
              className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer"
            >
              <input
                id={`${inputId}-${idx}`}
                type="checkbox"
                checked={selected.includes(opt)}
                onChange={() => toggleCheckboxOption(field.id, opt)}
                className="rounded border-slate-300 text-blue-600"
              />
              <span>{opt}</span>
            </label>
          ))}
        </div>
      );
    }

    if (field.type === "date") {
      return (
        <input
          id={inputId}
          type="date"
          required={field.required}
          value={typeof val === "string" ? val : ""}
          onChange={(e) => updateAnswer(field.id, e.target.value)}
          className="w-full sm:w-60 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
        />
      );
    }

    return (
      <input
        id={inputId}
        type="text"
        required={field.required}
        value={typeof val === "string" ? val : ""}
        placeholder={field.placeholder}
        onChange={(e) => updateAnswer(field.id, e.target.value)}
        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
      />
    );
  };

  if (loading) {
    return (
      <div className="py-12 text-center text-sm text-slate-500">
        フォームを読み込み中...
      </div>
    );
  }

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-lg font-bold text-slate-900">新規ご要望の登録</h1>
          <p className="text-xs text-slate-500 mt-0.5">
            カテゴリを選択し、各項目に沿ってご記入ください（特別な記法は不要です）。送信すると開発チームの管理チケットへ自動連携されます。
          </p>
        </div>
        <Link href="/" className="text-xs text-slate-600 hover:underline">
          ← 一覧へ戻る
        </Link>
      </div>

      {/* カテゴリ選択カード */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        {categories.map((cat) => {
          const active = cat.id === selectedCategoryId;
          return (
            <button
              key={cat.id}
              type="button"
              onClick={() => handleCategorySelect(cat.id)}
              className={`text-left p-4 rounded-xl border transition ${
                active
                  ? "bg-blue-50 border-blue-500 ring-1 ring-blue-500"
                  : "bg-white border-slate-200 hover:border-slate-300"
              }`}
            >
              <div className="text-sm font-bold text-slate-900">{cat.name}</div>
              <p className="text-xs text-slate-500 mt-1 leading-snug">
                {cat.description}
              </p>
            </button>
          );
        })}
      </div>

      {error && (
        <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">
          {error}
        </div>
      )}

      {currentCategory && (
        <form
          onSubmit={handleSubmit}
          className="bg-white rounded-xl border border-slate-200 p-6 space-y-5"
        >
          <div>
            <label
              htmlFor="request-title"
              className="block text-sm font-semibold text-slate-800 mb-1"
            >
              件名（タイトル）
              <span className="ml-1.5 text-xs text-red-600 font-normal">
                必須
              </span>
            </label>
            <input
              id="request-title"
              type="text"
              required
              maxLength={200}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="ご要望や事象の要約をご記入ください"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-blue-500 focus:outline-none"
            />
          </div>

          {currentCategory.fields.map((field) => {
            const inputId = `field-${currentCategory.id}-${field.id}`;
            if (field.type === "checkboxes") {
              return (
                <fieldset key={field.id}>
                  <legend className="block text-sm font-semibold text-slate-800 mb-1">
                    {field.label}
                    {field.required && (
                      <span className="ml-1.5 text-xs text-red-600 font-normal">
                        必須
                      </span>
                    )}
                  </legend>
                  {renderFieldInput(field, inputId)}
                </fieldset>
              );
            }
            return (
              <div key={field.id}>
                <label
                  htmlFor={inputId}
                  className="block text-sm font-semibold text-slate-800 mb-1"
                >
                  {field.label}
                  {field.required && (
                    <span className="ml-1.5 text-xs text-red-600 font-normal">
                      必須
                    </span>
                  )}
                </label>
                {renderFieldInput(field, inputId)}
              </div>
            );
          })}

          <div>
            <div className="block text-sm font-semibold text-slate-800 mb-1">
              画面キャプチャ・添付ファイル（任意）
            </div>
            <AttachmentUploader
              attachments={attachments}
              onChange={setAttachments}
              onUploadingChange={setUploading}
            />
          </div>

          <div className="pt-3 border-t border-slate-100 flex items-center justify-end gap-3">
            <Link
              href="/"
              className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              キャンセル
            </Link>
            <button
              type="submit"
              disabled={submitting || uploading}
              className="px-5 py-2 rounded-lg bg-blue-600 text-white text-xs font-semibold hover:bg-blue-700 disabled:opacity-50"
            >
              {submitting
                ? "送信中..."
                : uploading
                  ? "アップロード完了待ち..."
                  : "この内容で登録する"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

export default function NewRequestPage() {
  return (
    <Suspense
      fallback={
        <div className="py-12 text-center text-sm text-slate-500">
          フォームを読み込み中...
        </div>
      }
    >
      <NewRequestContent />
    </Suspense>
  );
}
