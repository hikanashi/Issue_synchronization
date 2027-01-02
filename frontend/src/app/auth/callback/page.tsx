"use client";

import React, { Suspense, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { completeHostedUiCallback, startHostedUiLogin } from "@/lib/auth";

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
    <div className="min-h-screen flex items-center justify-center bg-slate-50 px-4">
      <div className="w-full max-w-md bg-white rounded-xl shadow-sm border border-slate-200 p-8 text-center space-y-4">
        <h1 className="text-lg font-bold text-slate-900">
          {error ? "認証に失敗しました" : "認証を完了しています..."}
        </h1>
        {error ? (
          <>
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 text-left">
              {error}
            </div>
            <button
              type="button"
              onClick={handleRetry}
              className="w-full rounded-lg bg-blue-600 text-white py-2.5 text-sm font-medium hover:bg-blue-700"
            >
              Cognito ログイン画面へ戻る
            </button>
          </>
        ) : (
          <p className="text-xs text-slate-500">
            しばらくすると自動的にポータル画面へ移動します。
          </p>
        )}
      </div>
    </div>
  );
}

export default function AuthCallbackPage() {
  return (
    <Suspense
      fallback={
        <div className="min-h-screen flex items-center justify-center bg-slate-50 text-slate-500 text-sm">
          認証情報を確認中...
        </div>
      }
    >
      <AuthCallbackContent />
    </Suspense>
  );
}
