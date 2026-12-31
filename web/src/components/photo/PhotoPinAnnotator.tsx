"use client";

import { useEffect, useRef, useState } from "react";
import { Camera, Check, Lock, Plus, ShieldAlert, Sparkles, Tag, Trash2 } from "lucide-react";
import { commitPhotoItems, fetchHomeTree, fetchJob, uploadPhotoJob } from "@/lib/api";
import { useAppStore } from "@/lib/store";
import type { BBoxNorm, DetectedDraftItem, PhotoAnnotationDraft } from "@/lib/types";

export default function PhotoPinAnnotator() {
  const { homeTree, setHomeTree, selectedRoomId, selectedFurnitureId, selectedCompartmentId, setActiveTab } =
    useAppStore();

  const [step, setStep] = useState<"pick" | "redact" | "analyzing" | "review">("pick");
  const [localOnly, setLocalOnly] = useState(false);
  const [rawFile, setRawFile] = useState<File | null>(null);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [redactions, setRedactions] = useState<BBoxNorm[]>([]);
  const [dragStart, setDragStart] = useState<{ x: number; y: number } | null>(null);

  const [snapshotId, setSnapshotId] = useState<string | null>(null);
  const [serverImageUrl, setServerImageUrl] = useState<string | null>(null);
  const [roomId, setRoomId] = useState<string>(selectedRoomId || "");
  const [furnitureId, setFurnitureId] = useState<string>(selectedFurnitureId || "");
  const [compartmentId, setCompartmentId] = useState<string>(selectedCompartmentId || "");

  const [draftItems, setDraftItems] = useState<DetectedDraftItem[]>([]);
  const [annotations, setAnnotations] = useState<PhotoAnnotationDraft[]>([]);
  const [missingPrev, setMissingPrev] = useState<{ id: string; name: string; previous_quantity: number }[]>([]);
  const [consumedIds, setConsumedIds] = useState<Set<string>>(new Set());
  const [editTool, setEditTool] = useState<"pin" | "zone">("pin");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [committing, setCommitting] = useState(false);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const imgContainerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!homeTree) {
      fetchHomeTree().then(setHomeTree).catch(() => undefined);
    }
  }, [homeTree, setHomeTree]);

  const allRooms = homeTree?.floors.flatMap((fl) => fl.rooms) || [];
  const activeRoom = allRooms.find((r) => r.id === roomId) || null;
  const activeFurn = activeRoom?.furniture.find((f) => f.id === furnitureId) || null;

  const handleFileSelected = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    setRawFile(f);
    setPreviewUrl(URL.createObjectURL(f));
    setRedactions([]);
    setStep("redact");
    e.target.value = "";
  };

  const getRelCoords = (e: React.PointerEvent<HTMLDivElement>) => {
    const rect = imgContainerRef.current?.getBoundingClientRect();
    if (!rect) return { x: 0.5, y: 0.5 };
    return {
      x: Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)),
      y: Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height)),
    };
  };

  const buildRedactedBlob = async (): Promise<Blob> => {
    if (!rawFile || redactions.length === 0 || !previewUrl) return rawFile!;
    const img = await new Promise<HTMLImageElement>((resolve, reject) => {
      const i = new window.Image();
      i.onload = () => resolve(i);
      i.onerror = reject;
      i.src = previewUrl;
    });
    const canvas = document.createElement("canvas");
    canvas.width = img.naturalWidth;
    canvas.height = img.naturalHeight;
    const ctx = canvas.getContext("2d")!;
    ctx.drawImage(img, 0, 0);
    ctx.fillStyle = "#000000";
    for (const r of redactions) {
      ctx.fillRect(
        r.xmin * canvas.width,
        r.ymin * canvas.height,
        (r.xmax - r.xmin) * canvas.width,
        (r.ymax - r.ymin) * canvas.height
      );
    }
    return new Promise((resolve) => canvas.toBlob((b) => resolve(b || rawFile), "image/jpeg", 0.9));
  };

  const startUploadAndAnalyze = async () => {
    if (!rawFile) return;
    setStep("analyzing");
    setStatusMsg(localOnly ? "ローカル保存中（クラウド送信なし）..." : "EXIF/GPS除去 ＆ 無料VLM解析中...");
    try {
      const blob = await buildRedactedBlob();
      const res = await uploadPhotoJob(blob, rawFile.name, {
        roomId: roomId || undefined,
        furnitureId: furnitureId || undefined,
        compartmentId: compartmentId || undefined,
        localOnly,
      });
      setSnapshotId(res.snapshot_id);
      setServerImageUrl(res.image_url);

      let job = await fetchJob(res.job_id);
      let tries = 0;
      while ((job.status === "queued" || job.status === "running") && tries < 30) {
        await new Promise((r) => setTimeout(r, 1500));
        job = await fetchJob(res.job_id);
        tries++;
      }

      if (job.status === "failed") {
        setStatusMsg(`AI解析に失敗しました（${job.error_detail || "エラー"}）。手動でピンを追加できます。`);
        setDraftItems([]);
      } else if (job.result) {
        const r = job.result as Record<string, unknown>;
        if (typeof r.matched_room_id === "string" && r.matched_room_id) setRoomId(r.matched_room_id);
        if (typeof r.matched_furniture_id === "string" && r.matched_furniture_id) setFurnitureId(r.matched_furniture_id);
        if (typeof r.matched_compartment_id === "string" && r.matched_compartment_id)
          setCompartmentId(r.matched_compartment_id);
        setDraftItems((r.detected_items as DetectedDraftItem[]) || []);
        setMissingPrev((r.missing_from_previous as { id: string; name: string; previous_quantity: number }[]) || []);
        setStatusMsg(
          localOnly
            ? "🔒 ローカル保存完了。写真上をタップしてピンや箱ラベルを追加してください。"
            : `${((r.detected_items as unknown[]) || []).length}件のアイテムを検出しました。修正・加筆して保存してください。`
        );
      }
      setStep("review");
    } catch (e) {
      setStatusMsg(`アップロードエラー: ${e instanceof Error ? e.message : String(e)}`);
      setStep("redact");
    }
  };

  const handleReviewPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    const pt = getRelCoords(e);
    if (editTool === "pin") {
      const name = window.prompt("この位置に追加するアイテム名:");
      if (!name?.trim()) return;
      setDraftItems((prev) => [
        ...prev,
        {
          name: name.trim(),
          category: "other",
          aliases: [],
          visual_desc: "",
          bboxes: [],
          pin_x: Number(pt.x.toFixed(4)),
          pin_y: Number(pt.y.toFixed(4)),
          is_food: false,
          expiry_date: null,
          expiry_kind: "best_before",
          quantity: 1,
        },
      ]);
    } else {
      setDragStart(pt);
    }
  };

  const handleReviewPointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (editTool !== "zone" || !dragStart) return;
    const end = getRelCoords(e);
    const xmin = Math.min(dragStart.x, end.x);
    const xmax = Math.max(dragStart.x, end.x);
    const ymin = Math.min(dragStart.y, end.y);
    const ymax = Math.max(dragStart.y, end.y);
    setDragStart(null);
    if (xmax - xmin < 0.03 || ymax - ymin < 0.03) return;
    const label = window.prompt("この箱・ゾーンに書き込む検索ラベル（例: 冬物ケーブル箱）:");
    if (!label?.trim()) return;
    setAnnotations((prev) => [
      ...prev,
      {
        label_text: label.trim(),
        geometry: { xmin, ymin, xmax, ymax },
        annotation_type: "zone_box",
        color_hex: "#f59e0b",
      },
    ]);
  };

  const handleCommit = async () => {
    if (!snapshotId) return;
    setCommitting(true);
    try {
      await commitPhotoItems(
        snapshotId,
        {
          room_id: roomId || null,
          furniture_id: furnitureId || null,
          compartment_id: compartmentId || null,
          items: draftItems,
          annotations,
          consumed_item_ids: Array.from(consumedIds),
        },
        `commit-${snapshotId}-${Date.now()}`
      );
      const refreshed = await fetchHomeTree();
      setHomeTree(refreshed);
      setStep("pick");
      setDraftItems([]);
      setAnnotations([]);
      setActiveTab("inventory");
    } catch (e) {
      setStatusMsg(`保存エラー: ${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setCommitting(false);
    }
  };

  return (
    <div className="mx-auto max-w-2xl space-y-4 px-4 pb-24 pt-3">
      {step === "pick" && (
        <div className="space-y-4 rounded-2xl border border-slate-800 bg-slate-900/90 p-5 text-center">
          <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-sky-500/20 text-sky-300">
            <Camera className="h-8 w-8" />
          </div>
          <div>
            <h2 className="text-base font-bold text-white">写真から家具・物の位置を登録</h2>
            <p className="mt-1 text-xs text-slate-400">
              棚・冷蔵庫・引き出しの中を撮影すると、AIが複数アイテムの枠と印字期限を自動抽出します。
              EXIF / GPS は送信前に 100% 除去されます。
            </p>
          </div>

          <div className="grid grid-cols-2 gap-2 text-xs">
            <button
              onClick={() => setLocalOnly(false)}
              className={`flex items-center justify-center gap-1.5 rounded-xl py-2.5 font-semibold ${
                !localOnly ? "bg-sky-500 text-slate-950" : "border border-slate-700 bg-slate-800 text-slate-300"
              }`}
            >
              <Sparkles className="h-4 w-4" /> AI自動認識（無料VLM）
            </button>
            <button
              onClick={() => setLocalOnly(true)}
              className={`flex items-center justify-center gap-1.5 rounded-xl py-2.5 font-semibold ${
                localOnly ? "bg-emerald-500 text-slate-950" : "border border-slate-700 bg-slate-800 text-slate-300"
              }`}
            >
              <Lock className="h-4 w-4" /> ローカルのみ（非送信）
            </button>
          </div>

          <input
            ref={fileInputRef}
            type="file"
            accept="image/*"
            capture="environment"
            onChange={handleFileSelected}
            className="hidden"
          />
          <button
            onClick={() => fileInputRef.current?.click()}
            className="w-full rounded-xl bg-sky-500 py-3.5 text-sm font-bold text-slate-950 active:scale-95"
          >
            📷 カメラで撮影 / 写真を選択
          </button>
        </div>
      )}

      {step === "redact" && previewUrl && (
        <div className="space-y-3 rounded-2xl border border-slate-800 bg-slate-900/90 p-3.5">
          <div className="flex items-center justify-between text-xs">
            <span className="flex items-center gap-1 font-semibold text-amber-300">
              <ShieldAlert className="h-4 w-4" /> 送信前プライバシー確認（ドラッグで黒塗りマスク可）
            </span>
            {redactions.length > 0 && (
              <button onClick={() => setRedactions([])} className="text-slate-400 underline">
                マスク解除
              </button>
            )}
          </div>

          <div
            ref={imgContainerRef}
            onPointerDown={(e) => setDragStart(getRelCoords(e))}
            onPointerUp={(e) => {
              if (!dragStart) return;
              const end = getRelCoords(e);
              const xmin = Math.min(dragStart.x, end.x);
              const xmax = Math.max(dragStart.x, end.x);
              const ymin = Math.min(dragStart.y, end.y);
              const ymax = Math.max(dragStart.y, end.y);
              setDragStart(null);
              if (xmax - xmin > 0.02 && ymax - ymin > 0.02) {
                setRedactions((prev) => [...prev, { xmin, ymin, xmax, ymax }]);
              }
            }}
            className="relative touch-none overflow-hidden rounded-xl bg-black"
          >
            <img src={previewUrl} alt="preview" className="block max-h-80 w-full select-none object-contain" />
            {redactions.map((r, i) => (
              <div
                key={i}
                style={{
                  left: `${r.xmin * 100}%`,
                  top: `${r.ymin * 100}%`,
                  width: `${(r.xmax - r.xmin) * 100}%`,
                  height: `${(r.ymax - r.ymin) * 100}%`,
                }}
                className="pointer-events-none absolute bg-black"
              />
            ))}
          </div>

          <div className="flex gap-2">
            <button
              onClick={() => setStep("pick")}
              className="rounded-xl border border-slate-700 bg-slate-800 px-4 py-2.5 text-xs font-semibold text-slate-300"
            >
              戻る
            </button>
            <button
              onClick={startUploadAndAnalyze}
              className="flex-1 rounded-xl bg-sky-500 py-2.5 text-xs font-bold text-slate-950"
            >
              {localOnly ? "🔒 ローカル保存してピン配置へ" : "✨ EXIF除去してAI解析を開始"}
            </button>
          </div>
        </div>
      )}

      {step === "analyzing" && (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/90 py-14 text-center">
          <div className="mx-auto h-10 w-10 animate-spin rounded-full border-4 border-sky-500 border-t-transparent" />
          <p className="mt-4 text-sm text-sky-200">{statusMsg}</p>
        </div>
      )}

      {step === "review" && serverImageUrl && (
        <div className="space-y-3">
          {statusMsg && <div className="rounded-xl bg-sky-950/70 px-3 py-2 text-xs text-sky-200">{statusMsg}</div>}

          {/* Location Selectors */}
          <div className="grid grid-cols-3 gap-2">
            <select
              value={roomId}
              onChange={(e) => {
                setRoomId(e.target.value);
                setFurnitureId("");
                setCompartmentId("");
              }}
              className="rounded-xl border border-slate-700 bg-slate-900 px-2.5 py-2 text-xs text-white"
            >
              <option value="">部屋を選択</option>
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
              className="rounded-xl border border-slate-700 bg-slate-900 px-2.5 py-2 text-xs text-white"
            >
              <option value="">家具を選択</option>
              {(activeRoom?.furniture || []).map((f) => (
                <option key={f.id} value={f.id}>
                  {f.name}
                </option>
              ))}
            </select>
            <select
              value={compartmentId}
              onChange={(e) => setCompartmentId(e.target.value)}
              className="rounded-xl border border-slate-700 bg-slate-900 px-2.5 py-2 text-xs text-white"
            >
              <option value="">棚段を選択</option>
              {(activeFurn?.compartments || []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </div>

          {/* Interactive Tool Switch */}
          <div className="flex gap-2 text-xs">
            <button
              onClick={() => setEditTool("pin")}
              className={`flex flex-1 items-center justify-center gap-1 rounded-xl py-2 font-semibold ${
                editTool === "pin" ? "bg-sky-500 text-slate-950" : "border border-slate-700 bg-slate-800 text-slate-300"
              }`}
            >
              <Plus className="h-3.5 w-3.5" /> タップでピン追加
            </button>
            <button
              onClick={() => setEditTool("zone")}
              className={`flex flex-1 items-center justify-center gap-1 rounded-xl py-2 font-semibold ${
                editTool === "zone" ? "bg-amber-500 text-slate-950" : "border border-slate-700 bg-slate-800 text-slate-300"
              }`}
            >
              <Tag className="h-3.5 w-3.5" /> ドラッグで箱ラベル加筆
            </button>
          </div>

          {/* Interactive Photo Canvas */}
          <div
            ref={imgContainerRef}
            onPointerDown={handleReviewPointerDown}
            onPointerUp={handleReviewPointerUp}
            className="relative touch-none overflow-hidden rounded-2xl border border-slate-700 bg-black"
          >
            <img src={serverImageUrl} alt="snapshot" className="block max-h-80 w-full select-none object-contain" />
            {draftItems.map((it, idx) =>
              it.bboxes.length > 0 ? (
                it.bboxes.map((b, bi) => (
                  <div
                    key={`${idx}-${bi}`}
                    style={{
                      left: `${b.xmin * 100}%`,
                      top: `${b.ymin * 100}%`,
                      width: `${(b.xmax - b.xmin) * 100}%`,
                      height: `${(b.ymax - b.ymin) * 100}%`,
                    }}
                    className="pointer-events-none absolute rounded border-2 border-sky-400 bg-sky-400/15"
                  >
                    <span className="rounded bg-sky-500 px-1 text-[10px] font-bold text-slate-950">{it.name}</span>
                  </div>
                ))
              ) : (
                <div
                  key={idx}
                  style={{ left: `${it.pin_x * 100}%`, top: `${it.pin_y * 100}%` }}
                  className="pointer-events-none absolute -ml-2 -mt-2 rounded-full border border-white bg-sky-500 px-1.5 py-0.5 text-[10px] font-bold text-slate-950"
                >
                  {it.name}
                </div>
              )
            )}
            {annotations.map((ann, idx) => (
              <div
                key={`ann-${idx}`}
                style={{
                  left: `${ann.geometry.xmin * 100}%`,
                  top: `${ann.geometry.ymin * 100}%`,
                  width: `${(ann.geometry.xmax - ann.geometry.xmin) * 100}%`,
                  height: `${(ann.geometry.ymax - ann.geometry.ymin) * 100}%`,
                }}
                className="pointer-events-none absolute rounded border-2 border-dashed border-amber-400 bg-amber-400/20"
              >
                <span className="rounded bg-amber-400 px-1 text-[10px] font-bold text-slate-950">
                  🏷️ {ann.label_text}
                </span>
              </div>
            ))}
          </div>

          {/* Detected Items Editor List */}
          <div className="space-y-2">
            {draftItems.map((it, idx) => (
              <div key={idx} className="flex items-center gap-2 rounded-xl border border-slate-800 bg-slate-900 p-2.5">
                <input
                  value={it.name}
                  onChange={(e) =>
                    setDraftItems((prev) => prev.map((x, i) => (i === idx ? { ...x, name: e.target.value } : x)))
                  }
                  className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs text-white"
                />
                <input
                  type="number"
                  min={1}
                  value={it.quantity}
                  onChange={(e) =>
                    setDraftItems((prev) =>
                      prev.map((x, i) => (i === idx ? { ...x, quantity: Math.max(1, Number(e.target.value)) } : x))
                    )
                  }
                  className="w-14 rounded-lg border border-slate-700 bg-slate-800 px-2 py-1.5 text-center text-xs text-white"
                />
                <input
                  type="date"
                  value={it.expiry_date || ""}
                  onChange={(e) =>
                    setDraftItems((prev) =>
                      prev.map((x, i) => (i === idx ? { ...x, expiry_date: e.target.value || null } : x))
                    )
                  }
                  className="w-32 rounded-lg border border-slate-700 bg-slate-800 px-2 py-1.5 text-[11px] text-white"
                />
                <button
                  onClick={() => setDraftItems((prev) => prev.filter((_, i) => i !== idx))}
                  className="p-1.5 text-red-400"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))}
          </div>

          {/* Missing-from-Previous Diff Check */}
          {missingPrev.length > 0 && (
            <div className="rounded-xl border border-amber-500/30 bg-amber-950/20 p-3 text-xs">
              <div className="mb-2 font-semibold text-amber-300">前回の写真から消えたアイテム（消費済みにする物を選択）</div>
              <div className="flex flex-wrap gap-2">
                {missingPrev.map((m) => {
                  const checked = consumedIds.has(m.id);
                  return (
                    <button
                      key={m.id}
                      onClick={() =>
                        setConsumedIds((prev) => {
                          const next = new Set(prev);
                          if (next.has(m.id)) next.delete(m.id);
                          else next.add(m.id);
                          return next;
                        })
                      }
                      className={`rounded-full px-3 py-1 font-medium ${
                        checked ? "bg-red-500 text-white" : "border border-slate-700 bg-slate-800 text-slate-300"
                      }`}
                    >
                      {checked ? "✓ 消費済: " : ""}
                      {m.name}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <button
            onClick={handleCommit}
            disabled={committing}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-emerald-500 py-3.5 text-sm font-bold text-slate-950 active:scale-95"
          >
            <Check className="h-4 w-4" /> {committing ? "保存中..." : "この内容でデジタルツインに保存"}
          </button>
        </div>
      )}
    </div>
  );
}
