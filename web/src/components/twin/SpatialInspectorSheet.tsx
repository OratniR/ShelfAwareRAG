"use client";

import { useState } from "react";
import { Copy, Plus, RotateCcw, RotateCw, Ruler, Trash2, X } from "lucide-react";
import type { CompartmentNode, FloorNode, FurnitureNode, RoomNode } from "@/lib/types";

interface Props {
  floor: FloorNode;
  selectedRoom: RoomNode | null;
  selectedFurniture: FurnitureNode | null;
  calibrationMode: boolean;
  onToggleCalibration: () => void;
  onUpdateFloorSize: (width_m: number, depth_m: number) => void;
  onUpdateRoom: (roomId: string, patch: Partial<RoomNode>) => void;
  onDeleteRoom: (roomId: string) => void;
  onSplitRoomEdge: (roomId: string) => void;
  onResetRoomRect: (roomId: string) => void;
  onUpdateFurniture: (roomId: string, furnitureId: string, patch: Partial<FurnitureNode>) => void;
  onReassignFurnitureRoom: (fromRoomId: string, furnitureId: string, toRoomId: string) => void;
  onDuplicateFurniture: (roomId: string, furnitureId: string) => void;
  onDeleteFurniture: (roomId: string, furnitureId: string) => void;
  onClose: () => void;
}

const ROOM_COLORS = ["#38bdf8", "#fbbf24", "#4ade80", "#c084fc", "#f472b6", "#94a3b8"];

function Stepper({
  label,
  value,
  step = 0.05,
  min = 0.1,
  max = 30,
  onChange,
}: {
  label: string;
  value: number;
  step?: number;
  min?: number;
  max?: number;
  onChange: (next: number) => void;
}) {
  const clamp = (n: number) => Number(Math.max(min, Math.min(max, n)).toFixed(2));
  return (
    <div className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/70 px-2 py-1.5">
      <span className="text-[11px] text-slate-400">{label}</span>
      <div className="flex items-center gap-1">
        <button
          type="button"
          onClick={() => onChange(clamp(value - step))}
          className="h-6 w-6 rounded bg-slate-800 text-xs font-bold text-slate-200"
        >
          -
        </button>
        <input
          type="number"
          step={step}
          min={min}
          max={max}
          value={value}
          onChange={(e) => {
            const parsed = parseFloat(e.target.value);
            if (!Number.isNaN(parsed)) onChange(clamp(parsed));
          }}
          className="w-12 rounded bg-slate-900 text-center text-xs font-semibold text-white"
        />
        <button
          type="button"
          onClick={() => onChange(clamp(value + step))}
          className="h-6 w-6 rounded bg-slate-800 text-xs font-bold text-slate-200"
        >
          +
        </button>
      </div>
    </div>
  );
}

export default function SpatialInspectorSheet({
  floor,
  selectedRoom,
  selectedFurniture,
  calibrationMode,
  onToggleCalibration,
  onUpdateFloorSize,
  onUpdateRoom,
  onDeleteRoom,
  onSplitRoomEdge,
  onResetRoomRect,
  onUpdateFurniture,
  onReassignFurnitureRoom,
  onDuplicateFurniture,
  onDeleteFurniture,
  onClose,
}: Props) {
  const [newCompName, setNewCompName] = useState("");
  const [showFloorConfig, setShowFloorConfig] = useState(false);

  // 1. Furniture Inspector
  if (selectedRoom && selectedFurniture) {
    const comps = selectedFurniture.compartments || [];
    const updateComps = (next: CompartmentNode[]) => {
      const normalized = next.map((c, idx) => ({
        ...c,
        level_index: idx,
        relative_z_ratio: Number(((idx + 0.5) / Math.max(1, next.length)).toFixed(3)),
      }));
      onUpdateFurniture(selectedRoom.id, selectedFurniture.id, { compartments: normalized });
    };

    const handleAddComp = () => {
      const label = newCompName.trim() || `${comps.length + 1}段目`;
      updateComps([
        ...comps,
        {
          id: `comp-new-${Date.now().toString(36)}`,
          furniture_id: selectedFurniture.id,
          name: label,
          level_index: comps.length,
          relative_z_ratio: 0.5,
          item_count: 0,
          urgent_count: 0,
          latest_snapshot: null,
        },
      ]);
      setNewCompName("");
    };

    return (
      <div className="absolute inset-x-2 bottom-2 z-20 max-h-[46%] overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900/95 p-3 shadow-2xl backdrop-blur">
        <div className="flex items-center justify-between gap-2">
          <input
            value={selectedFurniture.name}
            onChange={(e) => onUpdateFurniture(selectedRoom.id, selectedFurniture.id, { name: e.target.value })}
            className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-sm font-bold text-white"
          />
          <button
            type="button"
            onClick={() => onDuplicateFurniture(selectedRoom.id, selectedFurniture.id)}
            title="複製"
            className="rounded-lg border border-slate-700 bg-slate-800 p-1.5 text-slate-200"
          >
            <Copy className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            onClick={() => onDeleteFurniture(selectedRoom.id, selectedFurniture.id)}
            title="削除"
            className="rounded-lg bg-red-500/20 p-1.5 text-red-300"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={onClose} className="p-1 text-slate-400">
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Rotation & Room assignment */}
        <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs">
          <button
            type="button"
            onClick={() =>
              onUpdateFurniture(selectedRoom.id, selectedFurniture.id, {
                rotation_deg: (((selectedFurniture.rotation_deg - 90) % 360) + 360) % 360,
              })
            }
            className="flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2 py-1 text-slate-200"
          >
            <RotateCcw className="h-3.5 w-3.5" /> -90°
          </button>
          <button
            type="button"
            onClick={() =>
              onUpdateFurniture(selectedRoom.id, selectedFurniture.id, {
                rotation_deg: (selectedFurniture.rotation_deg + 90) % 360,
              })
            }
            className="flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2 py-1 text-slate-200"
          >
            <RotateCw className="h-3.5 w-3.5" /> +90°
          </button>
          <button
            type="button"
            onClick={() =>
              onUpdateFurniture(selectedRoom.id, selectedFurniture.id, {
                rotation_deg: (selectedFurniture.rotation_deg + 15) % 360,
              })
            }
            className="rounded-lg border border-slate-700 bg-slate-800 px-2 py-1 text-slate-200"
          >
            +15° ({selectedFurniture.rotation_deg}°)
          </button>
          <select
            value={selectedRoom.id}
            onChange={(e) => onReassignFurnitureRoom(selectedRoom.id, selectedFurniture.id, e.target.value)}
            className="ml-auto rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200"
          >
            {floor.rooms.map((r) => (
              <option key={r.id} value={r.id}>
                部屋: {r.name}
              </option>
            ))}
          </select>
        </div>

        {/* Dimensions */}
        <div className="mt-2 grid grid-cols-2 gap-1.5">
          <Stepper
            label="幅(m)"
            value={selectedFurniture.width_m}
            min={0.2}
            max={10}
            onChange={(v) => onUpdateFurniture(selectedRoom.id, selectedFurniture.id, { width_m: v })}
          />
          <Stepper
            label="奥行(m)"
            value={selectedFurniture.depth_m}
            min={0.2}
            max={10}
            onChange={(v) => onUpdateFurniture(selectedRoom.id, selectedFurniture.id, { depth_m: v })}
          />
          <Stepper
            label="高さ(m)"
            value={selectedFurniture.height_m}
            min={0.1}
            max={3.5}
            onChange={(v) => onUpdateFurniture(selectedRoom.id, selectedFurniture.id, { height_m: v })}
          />
          <Stepper
            label="床高(m)"
            value={selectedFurniture.elevation_m}
            min={0}
            max={2.5}
            onChange={(v) => onUpdateFurniture(selectedRoom.id, selectedFurniture.id, { elevation_m: v })}
          />
        </div>

        {/* Compartments Editor */}
        <div className="mt-2.5 border-t border-slate-800 pt-2">
          <div className="mb-1.5 text-[11px] font-semibold text-slate-300">
            棚段・引き出し（下から順 / 3Dハイライト位置に連動）
          </div>
          <div className="space-y-1">
            {comps.map((c, idx) => (
              <div key={c.id} className="flex items-center gap-1.5">
                <span className="w-5 text-center text-[10px] text-slate-500">{idx + 1}</span>
                <input
                  value={c.name}
                  onChange={(e) =>
                    updateComps(comps.map((x, i) => (i === idx ? { ...x, name: e.target.value } : x)))
                  }
                  className="min-w-0 flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-white"
                />
                <button
                  type="button"
                  onClick={() => updateComps(comps.filter((_, i) => i !== idx))}
                  className="p-1 text-red-400"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
          <div className="mt-1.5 flex gap-1.5">
            <input
              value={newCompName}
              onChange={(e) => setNewCompName(e.target.value)}
              placeholder="新しい段・引き出し名"
              className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-white"
            />
            <button
              type="button"
              onClick={handleAddComp}
              className="flex items-center gap-1 rounded-lg bg-sky-500 px-2.5 py-1 text-xs font-bold text-slate-950"
            >
              <Plus className="h-3.5 w-3.5" /> 段追加
            </button>
          </div>
        </div>
      </div>
    );
  }

  // 2. Room Inspector
  if (selectedRoom) {
    return (
      <div className="absolute inset-x-2 bottom-2 z-20 rounded-2xl border border-slate-700 bg-slate-900/95 p-3 shadow-2xl backdrop-blur">
        <div className="flex items-center justify-between gap-2">
          <input
            value={selectedRoom.name}
            onChange={(e) => onUpdateRoom(selectedRoom.id, { name: e.target.value })}
            className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-sm font-bold text-white"
          />
          <button
            type="button"
            onClick={() => onDeleteRoom(selectedRoom.id)}
            title="部屋を削除"
            className="rounded-lg bg-red-500/20 p-1.5 text-red-300"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={onClose} className="p-1 text-slate-400">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
          <div className="flex items-center gap-1">
            {ROOM_COLORS.map((hex) => (
              <button
                key={hex}
                type="button"
                onClick={() => onUpdateRoom(selectedRoom.id, { color_hex: hex })}
                style={{ backgroundColor: hex }}
                className={`h-5 w-5 rounded-full border-2 ${
                  selectedRoom.color_hex === hex ? "border-white" : "border-transparent"
                }`}
              />
            ))}
          </div>
          <button
            type="button"
            onClick={() => onSplitRoomEdge(selectedRoom.id)}
            className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-slate-200"
          >
            角を追加（L字化）
          </button>
          <button
            type="button"
            onClick={() => onResetRoomRect(selectedRoom.id)}
            className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-slate-200"
          >
            矩形に整形
          </button>
        </div>
        <p className="mt-1.5 text-[11px] text-slate-400">
          青い辺ハンドルをドラッグで幅・奥行を伸縮、黄色の角ハンドルで頂点を自由に変形できます。
        </p>
      </div>
    );
  }

  // 3. Compact Floor Scale / Calibration Bar when nothing selected
  return (
    <div className="absolute bottom-2 left-2 right-2 z-20 rounded-xl border border-slate-800 bg-slate-900/90 px-3 py-2 text-xs backdrop-blur">
      <div className="flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => setShowFloorConfig((v) => !v)}
          className="font-semibold text-slate-300"
        >
          フロア寸法: {floor.width_m}m × {floor.depth_m}m {showFloorConfig ? "▲" : "▼"}
        </button>
        <button
          type="button"
          onClick={onToggleCalibration}
          className={`flex items-center gap-1 rounded-lg px-2.5 py-1 font-semibold ${
            calibrationMode
              ? "bg-emerald-500 text-slate-950"
              : "border border-slate-700 bg-slate-800 text-slate-200"
          }`}
        >
          <Ruler className="h-3.5 w-3.5" />
          {calibrationMode ? "図面上の2点をタップ中..." : "2点縮尺合わせ"}
        </button>
      </div>
      {showFloorConfig && (
        <div className="mt-2 grid grid-cols-2 gap-2">
          <Stepper
            label="フロア幅(m)"
            value={floor.width_m}
            step={0.5}
            min={3}
            max={30}
            onChange={(v) => onUpdateFloorSize(v, floor.depth_m)}
          />
          <Stepper
            label="フロア奥行(m)"
            value={floor.depth_m}
            step={0.5}
            min={3}
            max={30}
            onChange={(v) => onUpdateFloorSize(floor.width_m, v)}
          />
        </div>
      )}
    </div>
  );
}
