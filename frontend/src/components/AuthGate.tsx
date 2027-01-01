"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  AUTH_SESSION_CLEARED_EVENT,
  AuthSession,
  devSignIn,
  isDevAuthEnabled,
  restoreValidSession,
  signOutAndRedirect,
  startHostedUiLogin,
} from "@/lib/auth";
import {
  ACTIVE_CATEGORY_EVENT,
  buildNewRequestHref,
  getActiveCategory,
} from "@/lib/categorySelection";

export function AuthGate({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const isCallbackRoute = Boolean(pathname && pathname.startsWith("/auth/callback"));
  const devAuth = isDevAuthEnabled();

  const [session, setSession] = useState<AuthSession | null>(null);
  const [initialized, setInitialized] = useState(false);
  const [redirectError, setRedirectError] = useState<string | null>(null);
  const [devEmail, setDevEmail] = useState("customer@example.com");
  const [activeCategory, setActiveCategoryState] = useState("");
  const redirectTriggeredRef = useRef(false);

  useEffect(() => {
    setActiveCategoryState(getActiveCategory());
    const handleCategoryChange = (ev: Event) => {
      const custom = ev as CustomEvent<string>;
      setActiveCategoryState(
        typeof custom.detail === "string" ? custom.detail : getActiveCategory()
      );
    };
    window.addEventListener(ACTIVE_CATEGORY_EVENT, handleCategoryChange);
    return () => {
      window.removeEventListener(ACTIVE_CATEGORY_EVENT, handleCategoryChange);
    };
  }, [pathname]);

  useEffect(() => {
    if (isCallbackRoute) return;
    let active = true;
    restoreValidSession()
      .then((restored) => {
        if (!active) return;
        setSession(restored);
        setInitialized(true);
      })
      .catch(() => {
        if (!active) return;
        setSession(null);
        setInitialized(true);
      });

    const handleSessionCleared = () => {
      redirectTriggeredRef.current = false;
      setSession(null);
    };
    window.addEventListener(AUTH_SESSION_CLEARED_EVENT, handleSessionCleared);
    return () => {
      active = false;
      window.removeEventListener(AUTH_SESSION_CLEARED_EVENT, handleSessionCleared);
    };
  }, [isCallbackRoute]);

  useEffect(() => {
    if (isCallbackRoute || !initialized || session || devAuth) return;
    if (redirectTriggeredRef.current) return;
    redirectTriggeredRef.current = true;

    const returnTo = `${window.location.pathname}${window.location.search}`;
    startHostedUiLogin(returnTo).catch((err) => {
      setRedirectError(
        err instanceof Error ? err.message : "Cognito ログイン画面へのリダイレクトに失敗しました。"
      );
    });
  }, [isCallbackRoute, initialized, session, devAuth]);

  if (isCallbackRoute) {
    return <>{children}</>;
  }

  if (!initialized) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 text-slate-500 text-sm">
        読み込み中...
      </div>
    );
  }

  if (!session) {
    if (devAuth) {
      const handleDevLogin = (e: React.FormEvent) => {
        e.preventDefault();
        setSession(devSignIn(devEmail));
      };

      return (
        <div className="min-h-screen flex items-center justify-center bg-slate-50 px-4">
          <div className="w-full max-w-md bg-white rounded-xl shadow-sm border border-slate-200 p-8">
            <h1 className="text-xl font-bold text-slate-900">
              ユーザー要望・マイルストーン管理ポータル
            </h1>
            <p className="text-xs text-slate-500 mt-1">
              ローカル開発モード（<code>NEXT_PUBLIC_DEV_AUTH=true</code>）：任意のメールアドレスでログインできます。
            </p>
            <form onSubmit={handleDevLogin} className="mt-6 space-y-4">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  メールアドレス
                </label>
                <input
                  type="email"
                  required
                  value={devEmail}
                  onChange={(e) => setDevEmail(e.target.value)}
                  placeholder="user@example.co.jp"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <button
                type="submit"
                className="w-full rounded-lg bg-blue-600 text-white py-2.5 text-sm font-medium hover:bg-blue-700"
              >
                開発モードでログイン
              </button>
            </form>
          </div>
        </div>
      );
    }

    const handleManualRedirect = () => {
      setRedirectError(null);
      const returnTo = `${window.location.pathname}${window.location.search}`;
      startHostedUiLogin(returnTo).catch((err) => {
        setRedirectError(
          err instanceof Error ? err.message : "Cognito ログイン画面へのリダイレクトに失敗しました。"
        );
      });
    };

    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 px-4">
        <div className="w-full max-w-md bg-white rounded-xl shadow-sm border border-slate-200 p-8 text-center space-y-4">
          <h1 className="text-xl font-bold text-slate-900">
            ユーザー要望・マイルストーン管理ポータル
          </h1>
          <p className="text-xs text-slate-500">
            既存 Amazon Cognito の認証画面（Hosted UI）へ自動的にリダイレクトしています...
          </p>
          {redirectError && (
            <div className="p-3 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700 text-left">
              {redirectError}
            </div>
          )}
          <button
            type="button"
            onClick={handleManualRedirect}
            className="w-full rounded-lg bg-blue-600 text-white py-2.5 text-sm font-medium hover:bg-blue-700"
          >
            ログイン画面へ移動
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col">
      <header className="bg-white border-b border-slate-200 sticky top-0 z-10">
        <div className="max-w-6xl mx-auto px-4 h-14 flex items-center justify-between">
          <div className="flex items-center gap-6">
            <Link href="/" className="text-base font-bold text-slate-900">
              ユーザー要望・リリース管理ポータル
            </Link>
            <nav className="flex items-center gap-4 text-sm">
              <Link href="/" className="text-slate-600 hover:text-slate-900">
                要望・マイルストーン一覧
              </Link>
              <Link
                href={buildNewRequestHref(activeCategory)}
                className="px-3 py-1.5 rounded-lg bg-blue-600 text-white text-xs font-medium hover:bg-blue-700"
              >
                ＋ 新規要望を登録
              </Link>
            </nav>
          </div>
          <div className="flex items-center gap-3 text-xs text-slate-600">
            <span>{session.email}</span>
            <button
              type="button"
              onClick={() => {
                signOutAndRedirect();
                if (devAuth) {
                  setSession(null);
                }
              }}
              className="text-slate-500 hover:text-slate-800 underline"
            >
              ログアウト
            </button>
          </div>
        </div>
      </header>

      <main className="flex-1 max-w-6xl w-full mx-auto px-4 py-6">{children}</main>
    </div>
  );
}
