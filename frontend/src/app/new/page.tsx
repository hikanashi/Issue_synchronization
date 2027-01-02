"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import Link from "next/link";
import { createRequest, fetchCategories } from "@/lib/api";
import { getActiveCategory, setActiveCategory } from "@/lib/categorySelection";
import type { Attachment, CategorySchema, FormFieldSchema } from "@/lib/types";
import { AttachmentUploader } from "@/components/AttachmentUploader";
import { ErrorMessage, LoadingMessage, Spinner } from "@/components/Feedback";
import { Icon } from "@/components/Icon";

const EMPTY_ANSWERS: Record<string, unknown> = {};

function RequiredMark() {
  return <span className="ml-2 text-footnote font-normal text-label-secondary">必須</span>;
}

function NewRequestContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const queryCategory = searchParams.get("category") || "";
  const [categories, setCategories] = useState<CategorySchema[]>([]);
  const [selectedCategoryId, setSelectedCategoryId] = useState<string>("");
  const [appliedQueryCategory, setAppliedQueryCategory] = useState(queryCategory);
  const [title, setTitle] = useState("");
  const [answersByCategory, setAnswersByCategory] = useState<
    Record<string, Record<string, unknown>>
  >({});
  const answers = answersByCategory[selectedCategoryId] ?? EMPTY_ANSWERS;
  const [attachments, setAttachments] = useState<Attachment[]>([]);

  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [loadAttempt, setLoadAttempt] = useState(0);
  const retryLoad = () => {
    setLoadError(null);
    setLoading(true);
    setLoadAttempt((count) => count + 1);
  };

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
        setLoadError(err instanceof Error ? err.message : "カテゴリ定義の読み込みに失敗しました");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loadAttempt]);

  if (categories.length > 0 && queryCategory !== appliedQueryCategory) {
    setAppliedQueryCategory(queryCategory);
    if (
      queryCategory !== selectedCategoryId &&
      categories.some((c) => c.id === queryCategory)
    ) {
      setSelectedCategoryId(queryCategory);
      setError(null);
    }
  }

  const currentCategory = categories.find((c) => c.id === selectedCategoryId);

  const handleCategorySelect = (catId: string) => {
    setSelectedCategoryId(catId);
    setActiveCategory(catId);
    setError(null);
  };

  const updateAnswer = (fieldId: string, value: unknown) => {
    setAnswersByCategory((prev) => ({
      ...prev,
      [selectedCategoryId]: { ...prev[selectedCategoryId], [fieldId]: value },
    }));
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
          className="field"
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
          className="field"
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
        <div>
          {field.options.map((opt, idx) => (
            <label
              key={opt}
              htmlFor={`${inputId}-${idx}`}
              className="flex min-h-11 cursor-pointer items-center gap-3 text-body pointer-fine:min-h-9"
            >
              <input
                id={`${inputId}-${idx}`}
                type="checkbox"
                checked={selected.includes(opt)}
                onChange={() => toggleCheckboxOption(field.id, opt)}
                className="h-5 w-5 shrink-0 accent-accent-fill"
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
          className="field sm:w-60"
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
        className="field"
      />
    );
  };

  if (loading) {
    return <LoadingMessage>フォームを読み込んでいます</LoadingMessage>;
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <Link href="/" className="btn btn-plain -ml-2">
          <Icon name="back" />
          要望一覧
        </Link>
        <h1 className="mt-1 text-title">要望を登録</h1>
        <p className="mt-1 text-subhead text-label-secondary">
          カテゴリを選び、各項目に記入してください。内容は開発チームに届きます。
        </p>
      </div>

      {loadError && <ErrorMessage onRetry={retryLoad}>{loadError}</ErrorMessage>}

      <div role="group" aria-label="カテゴリ" className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {categories.map((cat) => {
          const active = cat.id === selectedCategoryId;
          return (
            <button
              key={cat.id}
              type="button"
              aria-pressed={active}
              onClick={() => handleCategorySelect(cat.id)}
              className={`card flex flex-col items-start gap-1 border-2 p-4 text-left transition-colors ${
                active ? "border-accent" : "border-transparent hover:border-separator"
              }`}
            >
              <span className="flex w-full items-center justify-between gap-2 text-subhead font-semibold">
                {cat.name}
                {active && <Icon name="check" className="h-4 w-4 text-accent" />}
              </span>
              <span className="text-footnote text-label-secondary">{cat.description}</span>
            </button>
          );
        })}
      </div>

      {currentCategory && (
        <form
          onSubmit={handleSubmit}
          className="card space-y-5 p-4 sm:p-6"
        >
          <div>
            <label
              htmlFor="request-title"
              className="mb-1 block text-subhead font-semibold"
            >
              件名
              <RequiredMark />
            </label>
            <input
              id="request-title"
              type="text"
              required
              maxLength={200}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="ご要望や事象の要約をご記入ください"
              className="field"
            />
          </div>

          {currentCategory.fields.map((field) => {
            const inputId = `field-${currentCategory.id}-${field.id}`;
            if (field.type === "checkboxes") {
              return (
                <fieldset key={field.id}>
                  <legend className="mb-1 block text-subhead font-semibold">
                    {field.label}
                    {field.required && <RequiredMark />}
                  </legend>
                  {renderFieldInput(field, inputId)}
                </fieldset>
              );
            }
            return (
              <div key={field.id}>
                <label
                  htmlFor={inputId}
                  className="mb-1 block text-subhead font-semibold"
                >
                  {field.label}
                  {field.required && <RequiredMark />}
                </label>
                {renderFieldInput(field, inputId)}
              </div>
            );
          })}

          <div>
            <div className="mb-1 block text-subhead font-semibold">
              画面キャプチャ・添付ファイル
            </div>
            <AttachmentUploader
              attachments={attachments}
              onChange={setAttachments}
              onUploadingChange={setUploading}
            />
          </div>

          {error && <ErrorMessage>{error}</ErrorMessage>}

          <div className="flex flex-wrap items-center justify-end gap-3 border-t border-separator pt-4">
            <Link href="/" className="btn btn-secondary">
              キャンセル
            </Link>
            <button type="submit" disabled={submitting || uploading} className="btn btn-primary">
              {(submitting || uploading) && <Spinner />}
              {submitting
                ? "登録しています"
                : uploading
                  ? "アップロードを待っています"
                  : "要望を登録"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

export default function NewRequestPage() {
  return (
    <Suspense fallback={<LoadingMessage>フォームを読み込んでいます</LoadingMessage>}>
      <NewRequestContent />
    </Suspense>
  );
}
