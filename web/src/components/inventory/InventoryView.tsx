"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Check, MapPin, Minus, Plus, RefreshCw, Trash2 } from "lucide-react";
import {
  adjustItemQuantity,
  createManualItem,
  deleteItem,
  fetchInventorySummary,
  patchItem,
  searchInventory,
} from "@/lib/api";
import { useAppStore } from "@/lib/store";
import type { SummaryItem } from "@/lib/types";

export default function InventoryView() {
  const { jumpToVisualLocation } = useAppStore();
  const [urgent, setUrgent] = useState<SummaryItem[]>([]);
  const [items, setItems] = useState<SummaryItem[]>([]);
  const [filterText, setFilterText] = useState("");
  const [filterMode, setFilterMode] = useState<"all" | "urgent" | "unplaced">("all");
  const [loading, setLoading] = useState(true);
  const [quickAddOpen, setQuickAddOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [newLoc, setNewLoc] = useState("");
  const [newExpiry, setNewExpiry] = useState("");
  const [newKind, setNewKind] = useState<"best_before" | "use_by">("best_before");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editExpiry, setEditExpiry] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await fetchInventorySummary();
      setUrgent(data.urgent);
      setItems(data.items);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const handleQty = async (item: SummaryItem, delta: number) => {
    await adjustItemQuantity(item.id, delta);
    await load();
  };

  const handleDelete = async (item: SummaryItem) => {
    await deleteItem(item.id);
    await load();
  };

  const handleQuickAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newName.trim()) return;
    await createManualItem({
      name: newName.trim(),
      legacy_location: newLoc.trim() || "未配置",
      expiry_date: newExpiry || null,
      expiry_kind: newKind,
    });
    setNewName("");
    setNewLoc("");
    setNewExpiry("");
    setQuickAddOpen(false);
    await load();
  };

  const handleSaveExpiry = async (item: SummaryItem) => {
    await patchItem(item.id, {
      expected_version: item.version,
      expiry_date: editExpiry || null,
      is_estimated: editExpiry ? 4 : 0,
    });
    setEditingId(null);
    await load();
  };

  const handleLocateOnMap = async (item: SummaryItem) => {
    const res = await searchInventory({ q: item.name });
    const exact = res.results.find((r) => r.id === item.id) || res.results[0];
    if (exact) {
      jumpToVisualLocation(exact);
    }
  };

  const filtered = items.filter((it) => {
    if (filterMode === "urgent" && !it.is_urgent) return false;
    if (filterMode === "unplaced" && (it.room_id || it.furniture_id)) return false;
    if (filterText.trim()) {
      const q = filterText.trim().toLowerCase();
      return it.name.toLowerCase().includes(q) || it.location_path.toLowerCase().includes(q);
    }
    return true;
  });

  const formatExpiryBadge = (it: SummaryItem) => {
    if (!it.expiry_date) return null;
    const isUseBy = it.expiry_kind === "use_by";
    const prefix = isUseBy ? "消費" : "賞味";
    const days = it.days_left;
    if (days !== null && days < 0) {
      return (
        <span className="rounded-full bg-red-500/20 px-2 py-0.5 text-xs font-semibold text-red-300">
          🔥 {prefix} {Math.abs(days)}日超過
        </span>
      );
    }
    if (days !== null && days === 0) {
      return (
        <span className="rounded-full bg-red-500/25 px-2 py-0.5 text-xs font-semibold text-red-200">
          ⚡ {prefix} 今日まで
        </span>
      );
    }
    if (it.is_urgent) {
      return (
        <span
          className={`rounded-full px-2 py-0.5 text-xs font-semibold ${
            isUseBy ? "bg-red-500/20 text-red-300" : "bg-amber-500/20 text-amber-300"
          }`}
        >
          ⏳ {prefix} 残{days}日
        </span>
      );
    }
    return (
      <span className="rounded-full bg-slate-700 px-2 py-0.5 text-xs text-slate-300">
        {prefix} {it.expiry_date}
      </span>
    );
  };

  return (
    <div className="mx-auto max-w-2xl space-y-4 px-4 pb-24 pt-3">
      {/* Urgent Expiry Alerts */}
      {urgent.length > 0 && (
        <section className="rounded-2xl border border-amber-500/30 bg-amber-950/25 p-3">
          <div className="mb-2 flex items-center gap-2 text-sm font-bold text-amber-300">
            <AlertTriangle className="h-4 w-4" />
            早く使いましょう（{urgent.length}件）
          </div>
          <div className="flex gap-2 overflow-x-auto pb-1">
            {urgent.slice(0, 6).map((it) => (
              <div
                key={it.id}
                className="min-w-[155px] shrink-0 rounded-xl border border-slate-700/80 bg-slate-900/90 p-2.5"
              >
                <div className="truncate text-sm font-semibold text-white">{it.name}</div>
                <div className="mt-0.5 truncate text-xs text-slate-400">📍 {it.location_path}</div>
                <div className="mt-2">{formatExpiryBadge(it)}</div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Search Filter + Quick Add */}
      <div className="flex items-center gap-2">
        <input
          type="search"
          value={filterText}
          onChange={(e) => setFilterText(e.target.value)}
          placeholder="品名・場所を絞り込み（1文字OK）"
          className="flex-1 rounded-xl border border-slate-700 bg-slate-800/90 px-3.5 py-2.5 text-sm text-white placeholder-slate-400 focus:border-sky-400 focus:outline-none"
        />
        <button
          onClick={() => setQuickAddOpen((v) => !v)}
          className="rounded-xl bg-sky-500 px-3.5 py-2.5 text-sm font-semibold text-slate-950 active:scale-95"
        >
          ＋追加
        </button>
        <button
          onClick={load}
          aria-label="再読み込み"
          className="rounded-xl border border-slate-700 bg-slate-800 p-2.5 text-slate-300 active:scale-95"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
        </button>
      </div>

      {/* Filter Pills */}
      <div className="flex gap-2">
        {(
          [
            ["all", `すべて (${items.length})`],
            ["urgent", `⚠️ 期限間近 (${urgent.length})`],
            ["unplaced", "📍 未配置"],
          ] as const
        ).map(([k, label]) => (
          <button
            key={k}
            onClick={() => setFilterMode(k)}
            className={`rounded-full px-3 py-1 text-xs font-medium transition ${
              filterMode === k
                ? "bg-sky-500 text-slate-950"
                : "border border-slate-700 bg-slate-800/70 text-slate-300"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {/* Manual Quick Add Form */}
      {quickAddOpen && (
        <form onSubmit={handleQuickAdd} className="space-y-2.5 rounded-2xl border border-slate-700 bg-slate-800/90 p-3.5">
          <div className="text-xs font-semibold text-sky-300">手動クイック登録（外出先からもOK）</div>
          <div className="grid grid-cols-2 gap-2">
            <input
              required
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="品名（例: 醤油）"
              className="rounded-lg border border-slate-600 bg-slate-900 px-3 py-2 text-sm text-white"
            />
            <input
              value={newLoc}
              onChange={(e) => setNewLoc(e.target.value)}
              placeholder="場所（例: 冷蔵庫）"
              className="rounded-lg border border-slate-600 bg-slate-900 px-3 py-2 text-sm text-white"
            />
          </div>
          <div className="flex items-center gap-2">
            <select
              value={newKind}
              onChange={(e) => setNewKind(e.target.value as "best_before" | "use_by")}
              className="rounded-lg border border-slate-600 bg-slate-900 px-2.5 py-2 text-xs text-white"
            >
              <option value="best_before">賞味期限</option>
              <option value="use_by">消費期限</option>
            </select>
            <input
              type="date"
              value={newExpiry}
              onChange={(e) => setNewExpiry(e.target.value)}
              className="flex-1 rounded-lg border border-slate-600 bg-slate-900 px-2.5 py-2 text-xs text-white"
            />
            <button type="submit" className="rounded-lg bg-sky-500 px-4 py-2 text-xs font-bold text-slate-950">
              登録
            </button>
          </div>
        </form>
      )}

      {/* Inventory Cards */}
      {loading && items.length === 0 ? (
        <div className="py-12 text-center text-sm text-slate-400">読み込み中...</div>
      ) : filtered.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-700 py-12 text-center text-sm text-slate-400">
          該当するアイテムがありません。下の 📷 ボタンか Siri から登録してください。
        </div>
      ) : (
        <div className="space-y-2.5">
          {filtered.map((it) => (
            <div
              key={it.id}
              className="flex items-center gap-3 rounded-2xl border border-slate-800 bg-slate-900/80 p-3"
            >
              {it.crop_thumb_url ? (
                <img
                  src={it.crop_thumb_url}
                  alt={it.name}
                  loading="lazy"
                  className="h-12 w-12 shrink-0 rounded-xl border border-slate-700 object-cover"
                />
              ) : (
                <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-slate-800 text-lg">
                  📦
                </div>
              )}

              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="truncate text-sm font-semibold text-white">{it.name}</span>
                  {formatExpiryBadge(it)}
                </div>
                <button
                  onClick={() => handleLocateOnMap(it)}
                  className="mt-1 flex items-center gap-1 text-left text-xs text-sky-400 hover:underline"
                >
                  <MapPin className="h-3 w-3 shrink-0" />
                  <span className="truncate">{it.location_path}</span>
                </button>

                {editingId === it.id ? (
                  <div className="mt-2 flex items-center gap-1.5">
                    <input
                      type="date"
                      value={editExpiry}
                      onChange={(e) => setEditExpiry(e.target.value)}
                      className="rounded-md border border-slate-600 bg-slate-800 px-2 py-1 text-xs text-white"
                    />
                    <button
                      onClick={() => handleSaveExpiry(it)}
                      className="rounded-md bg-emerald-500 p-1.5 text-slate-950"
                    >
                      <Check className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ) : (
                  <button
                    onClick={() => {
                      setEditingId(it.id);
                      setEditExpiry(it.expiry_date || "");
                    }}
                    className="mt-1 text-[11px] text-slate-500 underline"
                  >
                    期限編集
                  </button>
                )}
              </div>

              {/* Quantity Stepper + Consume */}
              <div className="flex shrink-0 items-center gap-1">
                <button
                  onClick={() => handleQty(it, -1)}
                  aria-label="1つ減らす"
                  className="flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 bg-slate-800 text-slate-200 active:scale-95"
                >
                  <Minus className="h-3.5 w-3.5" />
                </button>
                <span className="w-8 text-center text-xs font-bold text-white">
                  {it.quantity}
                  {it.quantity_unit}
                </span>
                <button
                  onClick={() => handleQty(it, 1)}
                  aria-label="1つ増やす"
                  className="flex h-8 w-8 items-center justify-center rounded-lg border border-slate-700 bg-slate-800 text-slate-200 active:scale-95"
                >
                  <Plus className="h-3.5 w-3.5" />
                </button>
                <button
                  onClick={() => handleDelete(it)}
                  aria-label="使い切り削除（Notion同期）"
                  className="ml-1 flex h-8 w-8 items-center justify-center rounded-lg bg-red-500/15 text-red-400 active:scale-95"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
