"use client";

import React, { Suspense, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { completeHostedUiCallback, startHostedUiLogin } from "@/lib/auth";
import { ErrorMessage, LoadingMessage } from "@/components/Feedback";

function callbackParamError(params: URLSearchParams): string | null {
  const oauthError = params.get("error");
  if (oauthError) return params.get("error_description") || oauthError;
  if (!params.get("code")) {
    return "認証コードが見つかりません。もう一度ログインをお試しください。";
  }
  return null;
}

function AuthCallbackContent() {
  const searchParams = useSearchParams();
  const startedRef = useRef(false);
  const [error, setError] = useState<string | null>(() =>
    callbackParamError(searchParams)
  );

  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;

    const code = searchParams.get("code");
    if (!code || callbackParamError(searchParams)) return;

    completeHostedUiCallback(code, searchParams.get("state"))
      .then(({ returnTo }) => {
        window.location.replace(returnTo || "/");
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : "認証処理に失敗しました。");
      });
  }, [searchParams]);

  const handleRetry = () => {
    setError(null);
    startHostedUiLogin("/").catch((err) => {
      setError(err instanceof Error ? err.message : "ログイン画面への遷移に失敗しました。");
    });
  };

  return (
    <div className="flex min-h-screen items-center justify-center px-4">
      <div className="card w-full max-w-md space-y-4 p-6 text-center sm:p-8">
        <h1 className="text-title">{error ? "ログインできませんでした" : "ログインしています"}</h1>
        {error ? (
          <>
            <ErrorMessage>{error}</ErrorMessage>
            <button type="button" onClick={handleRetry} className="btn btn-primary w-full">
              もう一度ログイン
            </button>
          </>
        ) : (
          <LoadingMessage>完了すると自動的に画面が切り替わります。</LoadingMessage>
        )}
      </div>
    </div>
  );
}

export default function AuthCallbackPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center">
          <LoadingMessage>ログイン情報を確認しています</LoadingMessage>
        </div>
      }
    >
      <AuthCallbackContent />
    </Suspense>
  );
}
