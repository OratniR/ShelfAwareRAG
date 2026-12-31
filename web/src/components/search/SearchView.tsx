"use client";

import { useRef, useState } from "react";
import { Camera, MapPin, Search, Sparkles } from "lucide-react";
import { searchByImage, searchInventory } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import type { SearchHit } from "@/lib/types";

export default function SearchView() {
  const { jumpToVisualLocation } = useAppStore();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchHit[]>([]);
  const [loading, setLoading] = useState(false);
  const [imageHint, setImageHint] = useState<string | null>(null);
  const [previewHit, setPreviewHit] = useState<SearchHit | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const runSearch = async (q: string) => {
    setQuery(q);
    if (!q.trim()) {
      setResults([]);
      return;
    }
    setLoading(true);
    setImageHint(null);
    try {
      const res = await searchInventory({ q: q.trim() });
      setResults(res.results);
    } finally {
      setLoading(false);
    }
  };

  const handlePhotoQuery = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setLoading(true);
    try {
      const res = await searchByImage(file);
      const itemName = String(res.extracted?.item_name || "");
      setImageHint(itemName ? `写真認識: 「${itemName}」で検索` : "写真から検索しました");
      setResults(res.results);
    } catch (err) {
      setImageHint(`画像検索エラー: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setLoading(false);
      e.target.value = "";
    }
  };

  return (
    <div className="mx-auto max-w-2xl space-y-4 px-4 pb-24 pt-3">
      {/* Search Bar + Camera Query */}
      <div className="flex items-center gap-2">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
          <input
            type="search"
            value={query}
            onChange={(e) => runSearch(e.target.value)}
            placeholder="品名・見た目（赤いキャップ）・箱ラベルで検索"
            className="w-full rounded-xl border border-slate-700 bg-slate-800/90 py-2.5 pl-10 pr-3 text-sm text-white placeholder-slate-400 focus:border-sky-400 focus:outline-none"
          />
        </div>
        <input
          ref={fileRef}
          type="file"
          accept="image/*"
          capture="environment"
          onChange={handlePhotoQuery}
          className="hidden"
        />
        <button
          onClick={() => fileRef.current?.click()}
          title="カメラで類似・場所検索"
          className="flex h-10 w-10 items-center justify-center rounded-xl border border-sky-500/40 bg-sky-500/15 text-sky-300 active:scale-95"
        >
          <Camera className="h-5 w-5" />
        </button>
      </div>

      {imageHint && (
        <div className="flex items-center gap-2 rounded-xl bg-sky-950/60 px-3 py-2 text-xs text-sky-200">
          <Sparkles className="h-3.5 w-3.5 shrink-0" />
          <span>{imageHint}</span>
        </div>
      )}

      {loading && <div className="py-8 text-center text-sm text-slate-400">検索中...</div>}

      {/* Visual Search Results */}
      <div className="space-y-3">
        {results.map((hit) => (
          <div
            key={`${hit.result_type}-${hit.id}`}
            className="rounded-2xl border border-slate-800 bg-slate-900/90 p-3.5"
          >
            <div className="flex items-start gap-3">
              {hit.crop_thumb_url ? (
                <img
                  src={hit.crop_thumb_url}
                  alt={hit.name}
                  className="h-14 w-14 shrink-0 rounded-xl border border-slate-700 object-cover"
                />
              ) : (
                <div className="flex h-14 w-14 shrink-0 items-center justify-center rounded-xl bg-slate-800 text-xl">
                  {hit.result_type === "annotation" ? "🏷️" : "📦"}
                </div>
              )}

              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="truncate text-base font-bold text-white">{hit.name}</span>
                  {hit.quantity > 1 && (
                    <span className="rounded-full bg-slate-700 px-2 py-0.5 text-xs text-slate-200">
                      ×{hit.quantity}
                    </span>
                  )}
                </div>
                <div className="mt-1 flex items-center gap-1 text-xs font-medium text-sky-300">
                  <MapPin className="h-3.5 w-3.5 shrink-0" />
                  <span className="truncate">{hit.location_path}</span>
                </div>
                {hit.visual_desc && <p className="mt-1 text-xs text-slate-400">{hit.visual_desc}</p>}
              </div>
            </div>

            <div className="mt-3 flex gap-2">
              <button
                onClick={() => jumpToVisualLocation(hit)}
                className="flex-1 rounded-xl bg-sky-500 py-2 text-xs font-bold text-slate-950 active:scale-95"
              >
                🏠 2D/3D空間で場所を見る
              </button>
              {hit.snapshot_url && (
                <button
                  onClick={() => setPreviewHit(hit)}
                  className="rounded-xl border border-slate-700 bg-slate-800 px-3 py-2 text-xs font-semibold text-slate-200 active:scale-95"
                >
                  📷 実写ピン表示
                </button>
              )}
            </div>
          </div>
        ))}
      </div>

      {/* On-Demand Snapshot Pin Modal */}
      {previewHit && previewHit.snapshot_url && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4"
          onClick={() => setPreviewHit(null)}
        >
          <div
            className="w-full max-w-lg overflow-hidden rounded-2xl border border-slate-700 bg-slate-900"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
              <div>
                <div className="text-sm font-bold text-white">{previewHit.name}</div>
                <div className="text-xs text-sky-300">{previewHit.location_path}</div>
              </div>
              <button onClick={() => setPreviewHit(null)} className="text-xs text-slate-400">
                閉じる
              </button>
            </div>
            <div className="relative w-full bg-black">
              <img src={previewHit.snapshot_url} alt={previewHit.name} className="block w-full object-contain" />
              {previewHit.bboxes.map((b, idx) => (
                <div
                  key={idx}
                  style={{
                    left: `${b.xmin * 100}%`,
                    top: `${b.ymin * 100}%`,
                    width: `${(b.xmax - b.xmin) * 100}%`,
                    height: `${(b.ymax - b.ymin) * 100}%`,
                  }}
                  className="pointer-events-none absolute animate-pulse rounded-md border-2 border-amber-400 bg-amber-400/20 shadow-[0_0_16px_rgba(251,191,36,0.7)]"
                />
              ))}
              {previewHit.bboxes.length === 0 && previewHit.pin_x !== null && previewHit.pin_y !== null && (
                <div
                  style={{ left: `${previewHit.pin_x * 100}%`, top: `${previewHit.pin_y * 100}%` }}
                  className="pointer-events-none absolute -ml-3 -mt-3 h-6 w-6 animate-ping rounded-full bg-amber-400"
                />
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
