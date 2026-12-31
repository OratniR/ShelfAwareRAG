"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useRef, useState } from "react";
import { Box, Camera, Layers, Plus, Save, Upload } from "lucide-react";
import { fetchHomeTree, fetchJob, saveFloorLayout, searchInventory, uploadFloorplanJob } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import type { FloorNode, FurnitureNode, RoomNode, SearchHit } from "@/lib/types";
import SpatialErrorBoundary from "./SpatialErrorBoundary";

const FloorPlan2DEditor = dynamic(() => import("./FloorPlan2DEditor"), {
  ssr: false,
  loading: () => <div className="flex h-full items-center justify-center text-xs text-slate-400">2Dエディタ読込中...</div>,
});

const Home3DViewer = dynamic(() => import("./Home3DViewer"), {
  ssr: false,
  loading: () => <div className="flex h-full items-center justify-center text-xs text-slate-400">3D空間エンジン読込中...</div>,
});

const FURNITURE_PRESETS: { label: string; type: string; w: number; d: number; h: number; color: string }[] = [
  { label: "冷蔵庫", type: "fridge", w: 0.7, d: 0.7, h: 1.8, color: "#cbd5e1" },
  { label: "棚・ラック", type: "shelf", w: 1.0, d: 0.4, h: 1.5, color: "#64748b" },
  { label: "引き出し", type: "drawer", w: 0.8, d: 0.45, h: 0.9, color: "#78716c" },
  { label: "クローゼット", type: "closet", w: 1.4, d: 0.6, h: 2.0, color: "#6366f1" },
  { label: "デスク", type: "desk", w: 1.2, d: 0.6, h: 0.75, color: "#0f766e" },
  { label: "収納箱", type: "box", w: 0.5, d: 0.4, h: 0.4, color: "#ca8a04" },
];

export default function SpatialMapView() {
  const {
    homeTree,
    setHomeTree,
    focusedHit,
    setFocusedHit,
    selectedRoomId,
    selectedFurnitureId,
    setSelection,
    setActiveTab,
  } = useAppStore();

  const [viewMode, setViewMode] = useState<"2d" | "3d">("2d");
  const [modeInitialized, setModeInitialized] = useState(false);
  const [activeFloorIdx, setActiveFloorIdx] = useState(0);
  const [traceOpacity, setTraceOpacity] = useState(0.45);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [furnItems, setFurnItems] = useState<SearchHit[]>([]);
  const fpInputRef = useRef<HTMLInputElement>(null);

  const loadTree = useCallback(async () => {
    try {
      const tree = await fetchHomeTree();
      setHomeTree(tree);
      if (!modeInitialized) {
        const firstFloor = tree.floors[0];
        if (firstFloor && firstFloor.rooms.length > 0) {
          setViewMode("3d");
        } else {
          setViewMode("2d");
          setStatusMsg("まずは「図面読込」または「＋ 部屋」で間取りを作成してください。");
        }
        setModeInitialized(true);
      }
    } catch (e) {
      setStatusMsg(`空間データの取得に失敗しました: ${e instanceof Error ? e.message : String(e)}`);
    }
  }, [modeInitialized, setHomeTree]);

  useEffect(() => {
    loadTree();
  }, [loadTree]);

  useEffect(() => {
    if (!selectedFurnitureId) {
      setFurnItems([]);
      return;
    }
    searchInventory({ furniture_id: selectedFurnitureId })
      .then((res) => setFurnItems(res.results))
      .catch(() => setFurnItems([]));
  }, [selectedFurnitureId]);

  const floor: FloorNode | undefined = homeTree?.floors[activeFloorIdx];

  const updateFloorLocal = (updater: (f: FloorNode) => FloorNode) => {
    if (!homeTree || !floor) return;
    const nextFloors = homeTree.floors.map((fl, i) => (i === activeFloorIdx ? updater(fl) : fl));
    setHomeTree({ ...homeTree, floors: nextFloors });
    setDirty(true);
  };

  const handleAddRoom = () => {
    if (!floor) return;
    const idx = floor.rooms.length;
    const ox = (idx % 2) * 4.2 + 0.5;
    const oy = Math.floor(idx / 2) * 3.4 + 0.5;
    const newRoom: RoomNode = {
      id: `room-new-${Date.now().toString(36)}`,
      floor_id: floor.id,
      name: `部屋${idx + 1}`,
      room_type: "other",
      aliases: [],
      polygon: [
        [ox, oy],
        [ox + 3.8, oy],
        [ox + 3.8, oy + 3.0],
        [ox, oy + 3.0],
      ],
      wall_height_m: 2.4,
      color_hex: ["#38bdf8", "#fbbf24", "#4ade80", "#c084fc"][idx % 4],
      item_count: 0,
      urgent_count: 0,
      furniture: [],
    };
    updateFloorLocal((fl) => ({ ...fl, rooms: [...fl.rooms, newRoom] }));
    setSelection(newRoom.id, null);
    setViewMode("2d");
  };

  const handleAddFurniture = (preset: (typeof FURNITURE_PRESETS)[number]) => {
    if (!floor) return;
    const targetRoom = floor.rooms.find((r) => r.id === selectedRoomId) || floor.rooms[0];
    if (!targetRoom) {
      setStatusMsg("先に部屋を追加するか間取り図を読み込んでください");
      return;
    }
    const xs = targetRoom.polygon.map((p) => p[0]);
    const ys = targetRoom.polygon.map((p) => p[1]);
    const cx = xs.length ? Number(((Math.min(...xs) + Math.max(...xs)) / 2).toFixed(2)) : 2.0;
    const cy = ys.length ? Number(((Math.min(...ys) + Math.max(...ys)) / 2).toFixed(2)) : 2.0;

    const newFurn: FurnitureNode = {
      id: `furn-new-${Date.now().toString(36)}`,
      room_id: targetRoom.id,
      name: preset.label,
      furniture_type: preset.type,
      aliases: [],
      x_m: cx,
      y_m: cy,
      width_m: preset.w,
      depth_m: preset.d,
      height_m: preset.h,
      elevation_m: 0,
      rotation_deg: 0,
      color_hex: preset.color,
      item_count: 0,
      urgent_count: 0,
      compartments: [],
      latest_snapshot: null,
    };
    updateFloorLocal((fl) => ({
      ...fl,
      rooms: fl.rooms.map((r) => (r.id === targetRoom.id ? { ...r, furniture: [...r.furniture, newFurn] } : r)),
    }));
    setSelection(targetRoom.id, newFurn.id);
    setViewMode("2d");
  };

  const handleSaveLayout = async () => {
    if (!floor) return;
    setSaving(true);
    setStatusMsg(null);
    try {
      const updated = await saveFloorLayout(floor.id, {
        expected_version: floor.version,
        width_m: floor.width_m,
        depth_m: floor.depth_m,
        rooms: floor.rooms,
      });
      setHomeTree(updated);
      setDirty(false);
      setStatusMsg("間取り・家具配置を保存しました");
    } catch (e) {
      setStatusMsg(`保存エラー: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setSaving(false);
    }
  };

  const handleFloorplanUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !floor) return;
    setStatusMsg("間取り図をアップロード・解析中...");
    try {
      const res = await uploadFloorplanJob(floor.id, file);
      let job = await fetchJob(res.job_id);
      let tries = 0;
      while ((job.status === "queued" || job.status === "running") && tries < 25) {
        await new Promise((r) => setTimeout(r, 1500));
        job = await fetchJob(res.job_id);
        tries++;
      }
      await loadTree();
      if (job.status === "succeeded" && job.result && Array.isArray(job.result.rooms) && job.result.rooms.length > 0) {
        const extractedRooms = job.result.rooms as RoomNode[];
        updateFloorLocal((fl) => ({
          ...fl,
          floorplan_image_path: res.floorplan_url,
          width_m: Number(job.result?.estimated_width_m || fl.width_m),
          depth_m: Number(job.result?.estimated_depth_m || fl.depth_m),
          rooms: extractedRooms,
        }));
        setViewMode("2d");
        setStatusMsg(`${extractedRooms.length}部屋を自動抽出しました。2Dで微調整して保存してください。`);
      } else {
        setViewMode("2d");
        setStatusMsg("間取り図を背景に配置しました（2Dエディタで部屋をなぞって作成できます）");
      }
    } catch (err) {
      setStatusMsg(`間取り図エラー: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      e.target.value = "";
    }
  };

  const selectedRoom = floor?.rooms.find((r) => r.id === selectedRoomId) || null;
  const selectedFurniture = selectedRoom?.furniture.find((f) => f.id === selectedFurnitureId) || null;

  return (
    <div className="relative flex h-[calc(100dvh-7.5rem)] flex-col">
      {/* Floating Top Controls */}
      <div className="z-20 flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-900/95 px-3 py-2">
        <div className="flex rounded-xl bg-slate-800 p-0.5 text-xs font-bold">
          <button
            onClick={() => setViewMode("2d")}
            className={`flex items-center gap-1 rounded-lg px-3 py-1.5 ${
              viewMode === "2d" ? "bg-sky-500 text-slate-950" : "text-slate-300"
            }`}
          >
            <Layers className="h-3.5 w-3.5" /> 2D編集
          </button>
          <button
            onClick={() => setViewMode("3d")}
            className={`flex items-center gap-1 rounded-lg px-3 py-1.5 ${
              viewMode === "3d" ? "bg-sky-500 text-slate-950" : "text-slate-300"
            }`}
          >
            <Box className="h-3.5 w-3.5" /> 3D空間
          </button>
        </div>

        <div className="flex items-center gap-1.5">
          <input
            ref={fpInputRef}
            type="file"
            accept="image/*,application/pdf"
            onChange={handleFloorplanUpload}
            className="hidden"
          />
          <button
            onClick={() => fpInputRef.current?.click()}
            className="flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-semibold text-slate-200"
          >
            <Upload className="h-3.5 w-3.5" /> 図面読込
          </button>
          <button
            onClick={handleAddRoom}
            className="flex items-center gap-1 rounded-xl border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs font-semibold text-slate-200"
          >
            <Plus className="h-3.5 w-3.5" /> 部屋
          </button>
          {dirty && (
            <button
              onClick={handleSaveLayout}
              disabled={saving}
              className="flex items-center gap-1 rounded-xl bg-emerald-500 px-3 py-1.5 text-xs font-bold text-slate-950"
            >
              <Save className="h-3.5 w-3.5" /> {saving ? "保存中" : "保存"}
            </button>
          )}
        </div>
      </div>

      {/* 2D Editor Toolbar (Trace opacity + Furniture stamps) */}
      {viewMode === "2d" && (
        <div className="flex items-center gap-2 overflow-x-auto border-b border-slate-800 bg-slate-950 px-3 py-2 text-xs">
          {floor?.floorplan_image_path && (
            <label className="flex shrink-0 items-center gap-1.5 text-slate-300">
              <span>図面透過</span>
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={traceOpacity}
                onChange={(e) => setTraceOpacity(Number(e.target.value))}
                className="w-16"
              />
            </label>
          )}
          <span className="shrink-0 text-slate-500">家具追加:</span>
          {FURNITURE_PRESETS.map((p) => (
            <button
              key={p.type}
              onClick={() => handleAddFurniture(p)}
              className="shrink-0 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-slate-200 active:scale-95"
            >
              ＋{p.label}
            </button>
          ))}
        </div>
      )}

      {statusMsg && (
        <div className="bg-sky-950/90 px-3 py-1.5 text-xs text-sky-200">{statusMsg}</div>
      )}

      {/* Main Spatial Canvas */}
      <div className="relative flex-1">
        {floor ? (
          <SpatialErrorBoundary resetKey={`${viewMode}-${floor.id}`} onFallbackTo2D={() => setViewMode("2d")}>
            {viewMode === "2d" ? (
              <FloorPlan2DEditor
                floor={floor}
                selectedRoomId={selectedRoomId}
                selectedFurnitureId={selectedFurnitureId}
                traceOpacity={traceOpacity}
                onSelectRoom={(rid) => setSelection(rid, null)}
                onSelectFurniture={(rid, fid) => setSelection(rid, fid)}
                onMoveFurniture={(rid, fid, x_m, y_m) =>
                  updateFloorLocal((fl) => ({
                    ...fl,
                    rooms: fl.rooms.map((r) =>
                      r.id === rid
                        ? { ...r, furniture: r.furniture.map((f) => (f.id === fid ? { ...f, x_m, y_m } : f)) }
                        : r
                    ),
                  }))
                }
                onMoveRoom={(rid, dx, dy) =>
                  updateFloorLocal((fl) => ({
                    ...fl,
                    rooms: fl.rooms.map((r) =>
                      r.id === rid
                        ? {
                            ...r,
                            polygon: r.polygon.map(([px, py]) => [Number((px + dx).toFixed(2)), Number((py + dy).toFixed(2))]),
                            furniture: r.furniture.map((f) => ({
                              ...f,
                              x_m: Number((f.x_m + dx).toFixed(2)),
                              y_m: Number((f.y_m + dy).toFixed(2)),
                            })),
                          }
                        : r
                    ),
                  }))
                }
              />
            ) : (
              <Home3DViewer
                floor={floor}
                selectedFurnitureId={selectedFurnitureId}
                highlightedZRatio={focusedHit?.comp_z_ratio ?? null}
                onSelectFurniture={(rid, fid) => setSelection(rid, fid)}
              />
            )}
          </SpatialErrorBoundary>
        ) : (
          <div className="flex h-full items-center justify-center text-sm text-slate-400">空間データを読み込み中...</div>
        )}

        {/* Drill-Down Bottom Sheet for Selected Furniture / Focused Search Hit */}
        {(selectedFurniture || focusedHit) && (
          <div className="absolute inset-x-2 bottom-2 z-20 max-h-[44%] overflow-y-auto rounded-2xl border border-slate-700 bg-slate-900/95 p-3.5 shadow-2xl backdrop-blur">
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="text-sm font-bold text-white">
                  {focusedHit ? `🔍 ${focusedHit.name}` : `🪑 ${selectedFurniture?.name}`}
                </div>
                <div className="text-xs text-sky-300">
                  {focusedHit ? focusedHit.location_path : `${selectedRoom?.name} > ${selectedFurniture?.name}`}
                </div>
              </div>
              <div className="flex items-center gap-2">
                {selectedFurniture && (
                  <button
                    onClick={() => setActiveTab("capture")}
                    className="flex items-center gap-1 rounded-lg bg-sky-500 px-2.5 py-1 text-xs font-bold text-slate-950"
                  >
                    <Camera className="h-3.5 w-3.5" /> 撮影登録
                  </button>
                )}
                <button
                  onClick={() => {
                    setFocusedHit(null);
                    setSelection(null, null);
                  }}
                  className="text-xs text-slate-400"
                >
                  閉じる
                </button>
              </div>
            </div>

            {/* Annotated Snapshot with Glowing Box */}
            {focusedHit?.snapshot_url && (
              <div className="relative mt-2.5 overflow-hidden rounded-xl border border-slate-700 bg-black">
                <img src={focusedHit.snapshot_url} alt={focusedHit.name} className="max-h-44 w-full object-contain" />
                {focusedHit.bboxes.map((b, i) => (
                  <div
                    key={i}
                    style={{
                      left: `${b.xmin * 100}%`,
                      top: `${b.ymin * 100}%`,
                      width: `${(b.xmax - b.xmin) * 100}%`,
                      height: `${(b.ymax - b.ymin) * 100}%`,
                    }}
                    className="pointer-events-none absolute animate-pulse rounded border-2 border-amber-400 bg-amber-400/20"
                  />
                ))}
              </div>
            )}

            {/* Items in Selected Furniture */}
            {furnItems.length > 0 && (
              <div className="mt-2.5 flex flex-wrap gap-1.5">
                {furnItems.map((it) => (
                  <button
                    key={it.id}
                    onClick={() => setFocusedHit(it)}
                    className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200"
                  >
                    {it.name} {it.quantity > 1 ? `×${it.quantity}` : ""}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
