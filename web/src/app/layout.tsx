import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ShelfAware | Home Digital Twin",
  description: "自宅デジタルツイン＆視覚在庫・賞味期限検索システム",
  appleWebApp: {
    capable: true,
    statusBarStyle: "black-translucent",
    title: "ShelfAware",
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 1,
  userScalable: false,
  viewportFit: "cover",
  themeColor: "#0f172a",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ja">
      <body className="antialiased selection:bg-sky-500/30">{children}</body>
    </html>
  );
}
