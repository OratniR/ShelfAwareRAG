"use client";

import { useEffect, useState } from "react";
import { ShieldCheck, Wifi } from "lucide-react";
import { fetchVlmStatus } from "@/lib/api";
import { useAppStore, type NetworkModePref } from "@/lib/store";

export default function SettingsView() {
  const { modePref, setModePref, lastPingMs } = useAppStore();
  const [status, setStatus] = useState<Awaited<ReturnType<typeof fetchVlmStatus>> | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    fetchVlmStatus()
      .then(setStatus)
      .catch((e) => setErr(String(e)));
  }, []);

  return (
    <div className="mx-auto max-w-2xl space-y-4 px-4 pb-24 pt-3">
      <section className="rounded-2xl border border-slate-800 bg-slate-900/90 p-4">
        <div className="flex items-center gap-2 text-sm font-bold text-white">
          <Wifi className="h-4 w-4 text-sky-400" />
          宅内 / 外出先 動作モード（Tailscale HTTPS 対応）
        </div>
        <p className="mt-1 text-xs text-slate-400">
          現在の応答 RTT: {lastPingMs !== null ? `${lastPingMs} ms` : "計測中..."}
          （25ms 未満は宅内 LAN Direct と判定）
        </p>
        <div className="mt-3 grid grid-cols-3 gap-2">
          {(
            [
              ["auto", "自動判定"],
              ["full", "🏠 空間優先"],
              ["lite", "🛒 軽量固定"],
            ] as [NetworkModePref, string][]
          ).map(([val, label]) => (
            <button
              key={val}
              onClick={() => setModePref(val)}
              className={`rounded-xl py-2 text-xs font-semibold ${
                modePref === val
                  ? "bg-sky-500 text-slate-950"
                  : "border border-slate-700 bg-slate-800 text-slate-300"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </section>

      <section className="rounded-2xl border border-slate-800 bg-slate-900/90 p-4">
        <div className="flex items-center gap-2 text-sm font-bold text-white">
          <ShieldCheck className="h-4 w-4 text-emerald-400" />
          AI・プライバシー・クォータ状況
        </div>
        {err && <p className="mt-2 text-xs text-red-400">{err}</p>}
        {status && (
          <div className="mt-3 space-y-2 text-xs text-slate-300">
            <div className="flex justify-between">
              <span className="text-slate-400">無料 VLM (Primary)</span>
              <span className="font-mono text-sky-300">
                {status.vlm.primary_configured ? status.vlm.active_model : "未設定 (ローカル手動のみ)"}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">VLM 本日利用回数</span>
              <span>
                {status.vlm.primary_daily_used} / {status.vlm.primary_daily_limit}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">フォールバック VLM</span>
              <span>
                {status.vlm.fallback_configured
                  ? `${status.vlm.fallback_model} (${status.vlm.fallback_daily_used}/${status.vlm.fallback_daily_limit})`
                  : "無効"}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Brave Search (今月)</span>
              <span>
                {status.brave_monthly_used} / {status.brave_monthly_limit}
              </span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-400">Notion 買い物リスト同期</span>
              <span>{status.notion_active ? "✅ 有効" : "未設定"}</span>
            </div>
            <div className="mt-2 rounded-xl bg-emerald-950/40 p-2.5 text-[11px] text-emerald-200">
              🔒 送信される写真はすべてサーバー側で EXIF / GPS 位置情報を完全除去してから VLM へ送信されます。
              撮影画面で「ローカルのみ」を選ぶとクラウド送信ゼロで手動ピン登録できます。
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
