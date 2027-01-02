import type { Metadata } from "next";
import "./globals.css";
import { AuthGate } from "@/components/AuthGate";

export const metadata: Metadata = {
  title: "ユーザー要望・リリース管理ポータル",
  description: "ご要望の登録・リリースマイルストーンの確認・開発チームとのコミュニケーション",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="ja">
      <body className="bg-canvas font-sans text-body text-label antialiased">
        <AuthGate>{children}</AuthGate>
      </body>
    </html>
  );
}
