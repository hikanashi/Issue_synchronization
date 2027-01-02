"use client";

import React, { useEffect, useRef, useState, useSyncExternalStore } from "react";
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
  buildNewRequestHref,
  getActiveCategory,
  subscribeActiveCategory,
} from "@/lib/categorySelection";
import { ErrorMessage, LoadingMessage } from "@/components/Feedback";
import { Icon } from "@/components/Icon";

const PORTAL_NAME = "ユーザー要望・リリース管理ポータル";

export function AuthGate({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const isCallbackRoute = Boolean(pathname && pathname.startsWith("/auth/callback"));
  const devAuth = isDevAuthEnabled();

  const [session, setSession] = useState<AuthSession | null>(null);
  const [initialized, setInitialized] = useState(false);
  const [redirectError, setRedirectError] = useState<string | null>(null);
  const [devEmail, setDevEmail] = useState("customer@example.com");
  const activeCategory = useSyncExternalStore(
    subscribeActiveCategory,
    getActiveCategory,
    () => ""
  );
  const redirectTriggeredRef = useRef(false);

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
        err instanceof Error ? err.message : "ログイン画面へ移動できませんでした。もう一度お試しください。"
      );
    });
  }, [isCallbackRoute, initialized, session, devAuth]);

  if (isCallbackRoute) {
    return <>{children}</>;
  }

  if (!initialized) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <LoadingMessage>読み込んでいます</LoadingMessage>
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
        <div className="flex min-h-screen items-center justify-center px-4">
          <div className="card w-full max-w-md p-6 sm:p-8">
            <h1 className="text-title">{PORTAL_NAME}</h1>
            <p className="mt-2 text-footnote text-label-secondary">
              ローカル開発モード（<code>NEXT_PUBLIC_DEV_AUTH=true</code>）：任意のメールアドレスでログインできます。
            </p>
            <form onSubmit={handleDevLogin} className="mt-6 space-y-4">
              <div>
                <label htmlFor="dev-email" className="mb-1 block text-subhead font-semibold">
                  メールアドレス
                </label>
                <input
                  id="dev-email"
                  type="email"
                  autoComplete="email"
                  required
                  value={devEmail}
                  onChange={(e) => setDevEmail(e.target.value)}
                  placeholder="user@example.co.jp"
                  className="field"
                />
              </div>
              <button type="submit" className="btn btn-primary w-full">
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
          err instanceof Error ? err.message : "ログイン画面へ移動できませんでした。もう一度お試しください。"
        );
      });
    };

    return (
      <div className="flex min-h-screen items-center justify-center px-4">
        <div className="card w-full max-w-md space-y-4 p-6 text-center sm:p-8">
          <h1 className="text-title">{PORTAL_NAME}</h1>
          {redirectError ? (
            <ErrorMessage>{redirectError}</ErrorMessage>
          ) : (
            <p className="text-subhead text-label-secondary">ログイン画面へ移動しています。</p>
          )}
          <button
            type="button"
            onClick={handleManualRedirect}
            className="btn btn-primary w-full"
          >
            ログイン画面へ移動
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col">
      <a
        href="#main"
        className="skip btn btn-primary sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-2 focus:z-20 focus:px-4"
      >
        本文へ移動
      </a>
      <header className="z-10 border-b border-separator bg-surface/80 backdrop-blur-xl sm:sticky sm:top-0">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 px-4 py-1.5">
          <Link href="/" className="inline-flex min-h-11 items-center text-headline">
            {PORTAL_NAME}
          </Link>
          <div className="flex w-full min-w-0 flex-wrap items-center justify-end gap-2 sm:w-auto sm:flex-1">
            <span className="min-w-0 flex-1 truncate text-footnote text-label-secondary sm:text-right">
              {session.email}
            </span>
            <button
              type="button"
              onClick={() => {
                signOutAndRedirect();
                // Clearing the session re-arms the automatic login, which would cancel the logout navigation.
                redirectTriggeredRef.current = true;
                if (devAuth) {
                  setSession(null);
                }
              }}
              className="btn btn-plain"
            >
              ログアウト
            </button>
            {!pathname?.startsWith("/new") && (
              <Link href={buildNewRequestHref(activeCategory)} className="btn btn-primary">
                <Icon name="plus" />
                要望を登録
              </Link>
            )}
          </div>
        </div>
      </header>

      <main id="main" tabIndex={-1} className="mx-auto w-full max-w-6xl flex-1 scroll-mt-16 px-4 py-6 outline-none">
        {children}
      </main>
    </div>
  );
}
