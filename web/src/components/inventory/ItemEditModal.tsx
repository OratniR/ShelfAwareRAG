"use client";

import { useEffect, useState } from "react";
import { X } from "lucide-react";
import { fetchHomeTree, patchItem } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import type { SummaryItem } from "@/lib/types";

interface Props {
  item: SummaryItem;
  onSaved: () => void;
  onClose: () => void;
}

export default function ItemEditModal({ item, onSaved, onClose }: Props) {
  const { homeTree, setHomeTree } = useAppStore();
  const [name, setName] = useState(item.name);
  const [quantity, setQuantity] = useState(item.quantity);
  const [quantityUnit, setQuantityUnit] = useState(item.quantity_unit || "");
  const [roomId, setRoomId] = useState(item.room_id || "");
  const [furnitureId, setFurnitureId] = useState(item.furniture_id || "");
  const [compartmentId, setCompartmentId] = useState(item.compartment_id || "");
  const [expiryKind, setExpiryKind] = useState<"best_before" | "use_by" | "unknown">(item.expiry_kind || "best_before");
  const [expiryDate, setExpiryDate] = useState(item.expiry_date || "");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!homeTree) {
      fetchHomeTree().then(setHomeTree).catch(() => undefined);
    }
  }, [homeTree, setHomeTree]);

  const allRooms = homeTree?.floors.flatMap((fl) => fl.rooms) || [];
  const activeRoom = allRooms.find((r) => r.id === roomId) || null;
  const activeFurn = activeRoom?.furniture.find((f) => f.id === furnitureId) || null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setSaving(true);
    setErr(null);
    try {
      await patchItem(item.id, {
        expected_version: item.version,
        name: name.trim(),
        quantity: Math.max(1, quantity),
        quantity_unit: quantityUnit.trim(),
        room_id: roomId || null,
        furniture_id: furnitureId || null,
        compartment_id: compartmentId || null,
        expiry_date: expiryDate || null,
        expiry_kind: expiryKind,
        is_estimated: expiryDate ? 4 : item.is_estimated,
      });
      onSaved();
      onClose();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/75 p-3 sm:items-center" onClick={onClose}>
      <form
        onSubmit={handleSubmit}
        onClick={(e) => e.stopPropagation()}
        className="w-full max-w-md space-y-3 rounded-2xl border border-slate-700 bg-slate-900 p-4 text-xs shadow-2xl"
      >
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-bold text-white">アイテム編集・場所割当</h3>
          <button type="button" onClick={onClose} className="p-1 text-slate-400">
            <X className="h-4 w-4" />
          </button>
        </div>

        {err && <div className="rounded-lg bg-red-950/60 px-2.5 py-1.5 text-red-300">{err}</div>}

        <div className="space-y-1">
          <label className="text-[11px] text-slate-400">品名</label>
          <input
            required
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
          />
        </div>

        <div className="grid grid-cols-2 gap-2">
          <div className="space-y-1">
            <label className="text-[11px] text-slate-400">数量</label>
            <input
              type="number"
              min={1}
              value={quantity}
              onChange={(e) => setQuantity(Math.max(1, Number(e.target.value)))}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            />
          </div>
          <div className="space-y-1">
            <label className="text-[11px] text-slate-400">単位</label>
            <input
              value={quantityUnit}
              onChange={(e) => setQuantityUnit(e.target.value)}
              placeholder="個 / 本 / 袋"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white"
            />
          </div>
        </div>

        <div className="space-y-1.5">
          <label className="text-[11px] text-slate-400">デジタルツイン保管場所（部屋 / 家具 / 棚段）</label>
          <div className="grid grid-cols-3 gap-1.5">
            <select
              value={roomId}
              onChange={(e) => {
                setRoomId(e.target.value);
                setFurnitureId("");
                setCompartmentId("");
              }}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-2 text-white"
            >
              <option value="">未配置</option>
              {allRooms.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </select>
            <select
              value={furnitureId}
              onChange={(e) => {
                setFurnitureId(e.target.value);
                setCompartmentId("");
              }}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-2 text-white"
            >
              <option value="">家具</option>
              {(activeRoom?.furniture || []).map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name}
                </option>
              ))}
            </select>
            <select
              value={compartmentId}
              onChange={(e) => setCompartmentId(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-2 text-white"
            >
              <option value="">棚段</option>
              {(activeFurn?.compartments || []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2">
          <div className="space-y-1">
            <label className="text-[11px] text-slate-400">期限種別</label>
            <select
              value={expiryKind}
              onChange={(e) => setExpiryKind(e.target.value as "best_before" | "use_by" | "unknown")}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-white"
            >
              <option value="best_before">賞味期限</option>
              <option value="use_by">消費期限</option>
              <option value="unknown">不明</option>
            </select>
          </div>
          <div className="space-y-1">
            <label className="text-[11px] text-slate-400">期限日</label>
            <input
              type="date"
              value={expiryDate}
              onChange={(e) => setExpiryDate(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-white"
            />
          </div>
        </div>

        <div className="flex justify-end gap-2 pt-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-slate-700 bg-slate-800 px-4 py-2 font-semibold text-slate-300"
          >
            キャンセル
          </button>
          <button
            type="submit"
            disabled={saving}
            className="rounded-xl bg-emerald-500 px-5 py-2 font-bold text-slate-950"
          >
            {saving ? "保存中..." : "保存"}
          </button>
        </div>
      </form>
    </div>
  );
}
