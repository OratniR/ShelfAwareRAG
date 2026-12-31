"use client";

import { useEffect, useRef, useState } from "react";
import type Konva from "konva";
import { Circle, Group, Image as KonvaImage, Layer, Line, Rect, Stage, Text, Transformer } from "react-konva";
import type { FloorNode, FurnitureNode, RoomNode } from "@/lib/types";

interface Props {
  floor: FloorNode;
  selectedRoomId: string | null;
  selectedFurnitureId: string | null;
  traceOpacity: number;
  roomsLocked: boolean;
  calibrationMode: boolean;
  onSelectEmpty: () => void;
  onSelectRoom: (roomId: string) => void;
  onSelectFurniture: (roomId: string, furnitureId: string) => void;
  onTransformFurniture: (
    roomId: string,
    furnitureId: string,
    patch: Partial<Pick<FurnitureNode, "x_m" | "y_m" | "width_m" | "depth_m" | "rotation_deg">>
  ) => void;
  onMoveRoom: (roomId: string, dx_m: number, dy_m: number) => void;
  onUpdateRoomPolygon: (roomId: string, polygon: [number, number][]) => void;
  onCalibrationMeasured: (measuredMetersOnCurrentGrid: number) => void;
}

const PX_PER_M = 48;
const SNAP_M = 0.05;

function snapM(v: number): number {
  return Number((Math.round(v / SNAP_M) * SNAP_M).toFixed(2));
}

function getTouchDist(t1: Touch, t2: Touch) {
  return Math.hypot(t1.clientX - t2.clientX, t1.clientY - t2.clientY);
}

function getTouchCenter(t1: Touch, t2: Touch) {
  return { x: (t1.clientX + t2.clientX) / 2, y: (t1.clientY + t2.clientY) / 2 };
}

export default function FloorPlan2DEditor({
  floor,
  selectedRoomId,
  selectedFurnitureId,
  traceOpacity,
  roomsLocked,
  calibrationMode,
  onSelectEmpty,
  onSelectRoom,
  onSelectFurniture,
  onTransformFurniture,
  onMoveRoom,
  onUpdateRoomPolygon,
  onCalibrationMeasured,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<Konva.Stage>(null);
  const trRef = useRef<Konva.Transformer>(null);
  const furnNodeRefs = useRef<Record<string, Konva.Group | null>>({});

  const [size, setSize] = useState({ width: 360, height: 420 });
  const [bgImg, setBgImg] = useState<HTMLImageElement | null>(null);
  const [stageScale, setStageScale] = useState(0.85);
  const [stagePos, setStagePos] = useState({ x: 20, y: 20 });
  const [isTransforming, setIsTransforming] = useState(false);
  const [calibPts, setCalibPts] = useState<[number, number][]>([]);

  const lastPinchDistRef = useRef<number | null>(null);
  const lastPinchCenterRef = useRef<{ x: number; y: number } | null>(null);

  useEffect(() => {
    const updateSize = () => {
      if (!containerRef.current) return;
      setSize({
        width: containerRef.current.clientWidth,
        height: Math.max(320, containerRef.current.clientHeight),
      });
    };
    updateSize();
    window.addEventListener("resize", updateSize);
    return () => window.removeEventListener("resize", updateSize);
  }, []);

  useEffect(() => {
    if (!floor.floorplan_image_path) {
      setBgImg(null);
      return;
    }
    const img = new window.Image();
    img.crossOrigin = "anonymous";
    img.src = floor.floorplan_image_path;
    img.onload = () => setBgImg(img);
  }, [floor.floorplan_image_path]);

  useEffect(() => {
    if (!calibrationMode) setCalibPts([]);
  }, [calibrationMode]);

  // Attach Konva Transformer to selected furniture
  useEffect(() => {
    const tr = trRef.current;
    if (!tr) return;
    if (selectedFurnitureId && !calibrationMode) {
      const node = furnNodeRefs.current[selectedFurnitureId];
      if (node) {
        tr.nodes([node]);
        tr.getLayer()?.batchDraw();
        return;
      }
    }
    tr.nodes([]);
    tr.getLayer()?.batchDraw();
  }, [selectedFurnitureId, floor, calibrationMode]);

  const floorW = floor.width_m * PX_PER_M;
  const floorH = floor.depth_m * PX_PER_M;

  // Preserve natural aspect ratio of uploaded floorplan image inside floor bounds
  let bgW = floorW;
  let bgH = floorH;
  if (bgImg && bgImg.naturalWidth > 0 && bgImg.naturalHeight > 0) {
    const imgAspect = bgImg.naturalWidth / bgImg.naturalHeight;
    const floorAspect = floorW / floorH;
    if (imgAspect > floorAspect) {
      bgW = floorW;
      bgH = floorW / imgAspect;
    } else {
      bgH = floorH;
      bgW = floorH * imgAspect;
    }
  }

  const handleTouchMove = (e: Konva.KonvaEventObject<TouchEvent>) => {
    const touches = e.evt.touches;
    if (touches.length !== 2) return;
    e.evt.preventDefault();
    const stage = stageRef.current;
    if (!stage) return;

    const p1 = touches[0];
    const p2 = touches[1];
    const dist = getTouchDist(p1, p2);
    const center = getTouchCenter(p1, p2);

    if (lastPinchDistRef.current !== null && lastPinchCenterRef.current !== null) {
      const oldScale = stageScale;
      const newScale = Math.max(0.35, Math.min(3.0, oldScale * (dist / lastPinchDistRef.current)));
      const rect = stage.container().getBoundingClientRect();
      const pointerX = center.x - rect.left;
      const pointerY = center.y - rect.top;

      const mousePointTo = {
        x: (pointerX - stagePos.x) / oldScale,
        y: (pointerY - stagePos.y) / oldScale,
      };
      const dx = center.x - lastPinchCenterRef.current.x;
      const dy = center.y - lastPinchCenterRef.current.y;

      setStageScale(Number(newScale.toFixed(3)));
      setStagePos({
        x: pointerX - mousePointTo.x * newScale + dx,
        y: pointerY - mousePointTo.y * newScale + dy,
      });
    }
    lastPinchDistRef.current = dist;
    lastPinchCenterRef.current = center;
  };

  const handleTouchEnd = () => {
    lastPinchDistRef.current = null;
    lastPinchCenterRef.current = null;
  };

  const handleWheel = (e: Konva.KonvaEventObject<WheelEvent>) => {
    e.evt.preventDefault();
    const stage = stageRef.current;
    if (!stage) return;
    const pointer = stage.getPointerPosition();
    if (!pointer) return;
    const oldScale = stageScale;
    const scaleBy = 1.08;
    const newScale = Math.max(0.35, Math.min(3.0, e.evt.deltaY > 0 ? oldScale / scaleBy : oldScale * scaleBy));
    const mousePointTo = {
      x: (pointer.x - stagePos.x) / oldScale,
      y: (pointer.y - stagePos.y) / oldScale,
    };
    setStageScale(Number(newScale.toFixed(3)));
    setStagePos({
      x: pointer.x - mousePointTo.x * newScale,
      y: pointer.y - mousePointTo.y * newScale,
    });
  };

  const handleStageClickOrTap = (e: Konva.KonvaEventObject<MouseEvent | TouchEvent>) => {
    const stage = stageRef.current;
    if (!stage) return;

    if (calibrationMode) {
      const pointer = stage.getPointerPosition();
      if (!pointer) return;
      const mx = (pointer.x - stagePos.x) / stageScale / PX_PER_M;
      const my = (pointer.y - stagePos.y) / stageScale / PX_PER_M;
      if (calibPts.length === 0) {
        setCalibPts([[mx, my]]);
      } else {
        const [x0, y0] = calibPts[0];
        const distM = Math.hypot(mx - x0, my - y0);
        setCalibPts([
          [x0, y0],
          [mx, my],
        ]);
        if (distM > 0.05) {
          onCalibrationMeasured(distM);
        }
      }
      return;
    }

    if (e.target === stage || e.target.name() === "floor-bg") {
      onSelectEmpty();
    }
  };

  // Grid lines every 1 meter
  const gridLines: number[][] = [];
  for (let x = 1; x < floor.width_m; x += 1) {
    gridLines.push([x * PX_PER_M, 0, x * PX_PER_M, floorH]);
  }
  for (let y = 1; y < floor.depth_m; y += 1) {
    gridLines.push([0, y * PX_PER_M, floorW, y * PX_PER_M]);
  }

  const selectedRoom = !roomsLocked ? floor.rooms.find((r) => r.id === selectedRoomId) || null : null;

  return (
    <div ref={containerRef} className="relative h-full w-full touch-none overflow-hidden bg-slate-950">
      {/* Zoom controls */}
      <div className="absolute right-3 top-3 z-10 flex flex-col gap-1.5">
        <button
          onClick={() => setStageScale((s) => Math.min(3.0, Number((s + 0.2).toFixed(2))))}
          aria-label="拡大"
          className="h-9 w-9 rounded-xl border border-slate-700 bg-slate-900/90 text-base font-bold text-white"
        >
          +
        </button>
        <button
          onClick={() => setStageScale((s) => Math.max(0.35, Number((s - 0.2).toFixed(2))))}
          aria-label="縮小"
          className="h-9 w-9 rounded-xl border border-slate-700 bg-slate-900/90 text-base font-bold text-white"
        >
          -
        </button>
        <button
          onClick={() => {
            const fit = Math.min((size.width - 32) / floorW, (size.height - 32) / floorH, 1.2);
            setStageScale(Number(Math.max(0.35, fit).toFixed(2)));
            setStagePos({ x: 16, y: 16 });
          }}
          className="rounded-xl border border-slate-700 bg-slate-900/90 px-1.5 py-1.5 text-[10px] font-bold text-slate-300"
        >
          全体
        </button>
      </div>

      <Stage
        ref={stageRef}
        width={size.width}
        height={size.height}
        scaleX={stageScale}
        scaleY={stageScale}
        x={stagePos.x}
        y={stagePos.y}
        draggable={!isTransforming && !calibrationMode}
        onDragEnd={(e) => {
          if (e.target === e.target.getStage()) {
            setStagePos({ x: e.target.x(), y: e.target.y() });
          }
        }}
        onTouchMove={handleTouchMove}
        onTouchEnd={handleTouchEnd}
        onWheel={handleWheel}
        onClick={handleStageClickOrTap}
        onTap={handleStageClickOrTap}
      >
        <Layer>
          {/* Floor boundary */}
          <Rect
            name="floor-bg"
            x={0}
            y={0}
            width={floorW}
            height={floorH}
            fill="#0f172a"
            stroke="#334155"
            strokeWidth={2}
          />

          {/* 1m Grid */}
          {gridLines.map((pts, idx) => (
            <Line key={idx} points={pts} stroke="#1e293b" strokeWidth={1} listening={false} />
          ))}

          {/* Aspect-ratio-preserving background blueprint */}
          {bgImg && traceOpacity > 0 && (
            <KonvaImage
              image={bgImg}
              x={0}
              y={0}
              width={bgW}
              height={bgH}
              opacity={traceOpacity}
              listening={false}
            />
          )}

          {/* Rooms */}
          {floor.rooms.map((room: RoomNode) => {
            const pts = room.polygon.flatMap(([x, y]) => [x * PX_PER_M, y * PX_PER_M]);
            const xs = room.polygon.map((p) => p[0]);
            const ys = room.polygon.map((p) => p[1]);
            const cx = xs.length ? ((Math.min(...xs) + Math.max(...xs)) / 2) * PX_PER_M : 60;
            const cy = ys.length ? ((Math.min(...ys) + Math.max(...ys)) / 2) * PX_PER_M : 60;
            const isSelected = room.id === selectedRoomId;

            return (
              <Group
                key={room.id}
                draggable={!roomsLocked && !calibrationMode}
                onTap={(e) => {
                  if (calibrationMode) return;
                  e.cancelBubble = true;
                  onSelectRoom(room.id);
                }}
                onClick={(e) => {
                  if (calibrationMode) return;
                  e.cancelBubble = true;
                  onSelectRoom(room.id);
                }}
                onDragEnd={(e) => {
                  if (roomsLocked) return;
                  const dx = snapM(e.target.x() / PX_PER_M);
                  const dy = snapM(e.target.y() / PX_PER_M);
                  e.target.position({ x: 0, y: 0 });
                  if (Math.abs(dx) >= 0.05 || Math.abs(dy) >= 0.05) {
                    onMoveRoom(room.id, dx, dy);
                  }
                }}
              >
                <Line
                  points={pts}
                  closed
                  fill={room.color_hex || "#334155"}
                  opacity={0.32}
                  stroke={isSelected ? "#38bdf8" : "#94a3b8"}
                  strokeWidth={isSelected ? 3 : 1.5}
                />
                <Text
                  x={cx - 55}
                  y={cy - 10}
                  width={110}
                  align="center"
                  text={`${room.name}${room.urgent_count > 0 ? ` (${room.urgent_count})` : ""}`}
                  fontSize={12}
                  fontStyle="bold"
                  fill="#f8fafc"
                  listening={false}
                />
              </Group>
            );
          })}

          {/* Selected Room Resize Handles (Edge midpoints for wall resize + Corner vertices for polygon shaping) */}
          {selectedRoom && !selectedFurnitureId && !calibrationMode && (
            <Group>
              {selectedRoom.polygon.map((pt, idx) => {
                const next = selectedRoom.polygon[(idx + 1) % selectedRoom.polygon.length];
                const midX = ((pt[0] + next[0]) / 2) * PX_PER_M;
                const midY = ((pt[1] + next[1]) / 2) * PX_PER_M;
                const edgeLen = Math.hypot(next[0] - pt[0], next[1] - pt[1]);
                const ex = next[0] - pt[0];
                const ey = next[1] - pt[1];
                const normLen = Math.max(edgeLen, 0.001);
                // Unit normal vector to this edge
                const nx = -ey / normLen;
                const ny = ex / normLen;

                return (
                  <Group key={`edge-${idx}`}>
                    {/* Live edge length label */}
                    <Text
                      x={midX - 24}
                      y={midY - 22}
                      width={48}
                      align="center"
                      text={`${edgeLen.toFixed(2)}m`}
                      fontSize={10}
                      fontStyle="bold"
                      fill="#7dd3fc"
                      listening={false}
                    />
                    {/* Orthogonal Edge Resize Handle */}
                    <Rect
                      x={midX - 8}
                      y={midY - 8}
                      width={16}
                      height={16}
                      cornerRadius={4}
                      fill="#0ea5e9"
                      stroke="#ffffff"
                      strokeWidth={1.5}
                      hitStrokeWidth={24}
                      draggable
                      onDragStart={(e) => {
                        e.cancelBubble = true;
                        setIsTransforming(true);
                      }}
                      onDragEnd={(e) => {
                        e.cancelBubble = true;
                        setIsTransforming(false);
                        const movedX = (e.target.x() + 8) / PX_PER_M - (pt[0] + next[0]) / 2;
                        const movedY = (e.target.y() + 8) / PX_PER_M - (pt[1] + next[1]) / 2;
                        // Project drag onto edge normal so rectangles stay crisp
                        const proj = snapM(movedX * nx + movedY * ny);
                        e.target.position({ x: midX - 8, y: midY - 8 });
                        if (Math.abs(proj) < 0.05) return;
                        const updated = selectedRoom.polygon.map((p, i): [number, number] => {
                          if (i === idx || i === (idx + 1) % selectedRoom.polygon.length) {
                            return [
                              snapM(Math.max(0, p[0] + nx * proj)),
                              snapM(Math.max(0, p[1] + ny * proj)),
                            ];
                          }
                          return p;
                        });
                        onUpdateRoomPolygon(selectedRoom.id, updated);
                      }}
                    />
                    {/* Corner Vertex Handle */}
                    <Circle
                      x={pt[0] * PX_PER_M}
                      y={pt[1] * PX_PER_M}
                      radius={7}
                      fill="#fbbf24"
                      stroke="#0f172a"
                      strokeWidth={2}
                      hitStrokeWidth={24}
                      draggable
                      onDragStart={(e) => {
                        e.cancelBubble = true;
                        setIsTransforming(true);
                      }}
                      onDragEnd={(e) => {
                        e.cancelBubble = true;
                        setIsTransforming(false);
                        const newX = snapM(Math.max(0, e.target.x() / PX_PER_M));
                        const newY = snapM(Math.max(0, e.target.y() / PX_PER_M));
                        const updated = selectedRoom.polygon.map((p, i): [number, number] =>
                          i === idx ? [newX, newY] : p
                        );
                        onUpdateRoomPolygon(selectedRoom.id, updated);
                      }}
                    />
                  </Group>
                );
              })}
            </Group>
          )}

          {/* Furniture */}
          {floor.rooms.flatMap((room: RoomNode) =>
            room.furniture.map((f: FurnitureNode) => {
              const fw = f.width_m * PX_PER_M;
              const fd = f.depth_m * PX_PER_M;
              const fx = f.x_m * PX_PER_M;
              const fy = f.y_m * PX_PER_M;
              const isSelected = f.id === selectedFurnitureId;

              return (
                <Group
                  key={f.id}
                  ref={(el) => {
                    furnNodeRefs.current[f.id] = el;
                  }}
                  x={fx}
                  y={fy}
                  rotation={f.rotation_deg}
                  draggable={!calibrationMode}
                  onTap={(e) => {
                    if (calibrationMode) return;
                    e.cancelBubble = true;
                    onSelectFurniture(room.id, f.id);
                  }}
                  onClick={(e) => {
                    if (calibrationMode) return;
                    e.cancelBubble = true;
                    onSelectFurniture(room.id, f.id);
                  }}
                  onDragStart={(e) => {
                    e.cancelBubble = true;
                    setIsTransforming(true);
                  }}
                  onDragEnd={(e) => {
                    e.cancelBubble = true;
                    setIsTransforming(false);
                    const nx = snapM(Math.max(0, e.target.x() / PX_PER_M));
                    const ny = snapM(Math.max(0, e.target.y() / PX_PER_M));
                    onTransformFurniture(room.id, f.id, { x_m: nx, y_m: ny });
                  }}
                  onTransformStart={() => setIsTransforming(true)}
                  onTransformEnd={(e) => {
                    setIsTransforming(false);
                    const node = e.target;
                    const sx = node.scaleX();
                    const sy = node.scaleY();
                    node.scaleX(1);
                    node.scaleY(1);
                    const newW = Math.max(0.2, snapM(f.width_m * sx));
                    const newD = Math.max(0.2, snapM(f.depth_m * sy));
                    const newX = snapM(Math.max(0, node.x() / PX_PER_M));
                    const newY = snapM(Math.max(0, node.y() / PX_PER_M));
                    const rawRot = ((node.rotation() % 360) + 360) % 360;
                    const snappedRot = Math.round(rawRot / 15) * 15 % 360;
                    onTransformFurniture(room.id, f.id, {
                      x_m: newX,
                      y_m: newY,
                      width_m: newW,
                      depth_m: newD,
                      rotation_deg: snappedRot,
                    });
                  }}
                >
                  <Rect
                    offsetX={fw / 2}
                    offsetY={fd / 2}
                    width={fw}
                    height={fd}
                    cornerRadius={4}
                    fill={isSelected ? "#0284c7" : f.urgent_count > 0 ? "#b45309" : f.color_hex || "#475569"}
                    stroke={isSelected ? "#fbbf24" : "#e2e8f0"}
                    strokeWidth={isSelected ? 2.5 : 1.2}
                  />
                  {/* Front-face indicator bar (+Y side = front of doors/drawers) */}
                  <Line
                    points={[-fw / 2 + 4, fd / 2 - 2, fw / 2 - 4, fd / 2 - 2]}
                    stroke="#38bdf8"
                    strokeWidth={3}
                    listening={false}
                  />
                  <Text
                    x={-fw / 2}
                    y={-7}
                    width={fw}
                    align="center"
                    text={f.name}
                    fontSize={10}
                    fontStyle="bold"
                    fill="#ffffff"
                    listening={false}
                  />
                </Group>
              );
            })
          )}

          {/* Konva Transformer for Furniture Resize & Rotation */}
          <Transformer
            ref={trRef}
            rotateEnabled
            keepRatio={false}
            anchorSize={14}
            anchorCornerRadius={4}
            rotateAnchorOffset={28}
            rotationSnaps={[0, 45, 90, 135, 180, 225, 270, 315]}
            rotationSnapTolerance={8}
            borderStroke="#fbbf24"
            anchorStroke="#0f172a"
            anchorFill="#fbbf24"
            boundBoxFunc={(oldBox, newBox) => {
              if (newBox.width < 12 || newBox.height < 12) return oldBox;
              return newBox;
            }}
          />

          {/* 2-Point Scale Calibration Overlay */}
          {calibrationMode && calibPts.length > 0 && (
            <Group listening={false}>
              {calibPts.map((pt, i) => (
                <Circle
                  key={i}
                  x={pt[0] * PX_PER_M}
                  y={pt[1] * PX_PER_M}
                  radius={7}
                  fill="#22c55e"
                  stroke="#ffffff"
                  strokeWidth={2}
                />
              ))}
              {calibPts.length === 2 && (
                <Line
                  points={[
                    calibPts[0][0] * PX_PER_M,
                    calibPts[0][1] * PX_PER_M,
                    calibPts[1][0] * PX_PER_M,
                    calibPts[1][1] * PX_PER_M,
                  ]}
                  stroke="#22c55e"
                  strokeWidth={3}
                  dash={[6, 4]}
                />
              )}
            </Group>
          )}
        </Layer>
      </Stage>
    </div>
  );
}
