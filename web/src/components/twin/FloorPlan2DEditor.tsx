"use client";

import { useEffect, useRef, useState } from "react";
import { Group, Image as KonvaImage, Layer, Line, Rect, Stage, Text } from "react-konva";
import type { FloorNode, FurnitureNode, RoomNode } from "@/lib/types";

interface Props {
  floor: FloorNode;
  selectedRoomId: string | null;
  selectedFurnitureId: string | null;
  traceOpacity: number;
  onSelectRoom: (roomId: string) => void;
  onSelectFurniture: (roomId: string, furnitureId: string) => void;
  onMoveFurniture: (roomId: string, furnitureId: string, x_m: number, y_m: number) => void;
  onMoveRoom: (roomId: string, dx_m: number, dy_m: number) => void;
}

const PX_PER_M = 48;

export default function FloorPlan2DEditor({
  floor,
  selectedRoomId,
  selectedFurnitureId,
  traceOpacity,
  onSelectRoom,
  onSelectFurniture,
  onMoveFurniture,
  onMoveRoom,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 360, height: 420 });
  const [bgImg, setBgImg] = useState<HTMLImageElement | null>(null);
  const [stageScale, setStageScale] = useState(0.85);
  const [stagePos, setStagePos] = useState({ x: 16, y: 16 });

  useEffect(() => {
    const updateSize = () => {
      if (!containerRef.current) return;
      setSize({
        width: containerRef.current.clientWidth,
        height: Math.max(360, containerRef.current.clientHeight),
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

  const floorW = floor.width_m * PX_PER_M;
  const floorH = floor.depth_m * PX_PER_M;

  return (
    <div ref={containerRef} className="relative h-full w-full overflow-hidden bg-slate-950">
      {/* Zoom controls */}
      <div className="absolute right-3 top-3 z-10 flex flex-col gap-1.5">
        <button
          onClick={() => setStageScale((s) => Math.min(2.2, Number((s + 0.15).toFixed(2))))}
          className="h-9 w-9 rounded-xl border border-slate-700 bg-slate-900/90 text-base font-bold text-white"
        >
          ＋
        </button>
        <button
          onClick={() => setStageScale((s) => Math.max(0.4, Number((s - 0.15).toFixed(2))))}
          className="h-9 w-9 rounded-xl border border-slate-700 bg-slate-900/90 text-base font-bold text-white"
        >
          −
        </button>
      </div>

      <Stage
        width={size.width}
        height={size.height}
        scaleX={stageScale}
        scaleY={stageScale}
        x={stagePos.x}
        y={stagePos.y}
        draggable
        onDragEnd={(e) => {
          if (e.target === e.target.getStage()) {
            setStagePos({ x: e.target.x(), y: e.target.y() });
          }
        }}
      >
        <Layer>
          {/* Grid background */}
          <Rect x={0} y={0} width={floorW} height={floorH} fill="#0f172a" stroke="#334155" strokeWidth={2} />

          {/* Semi-transparent floorplan trace image */}
          {bgImg && traceOpacity > 0 && (
            <KonvaImage image={bgImg} x={0} y={0} width={floorW} height={floorH} opacity={traceOpacity} listening={false} />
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
                draggable
                onTap={() => onSelectRoom(room.id)}
                onClick={() => onSelectRoom(room.id)}
                onDragEnd={(e) => {
                  const dx = e.target.x() / PX_PER_M;
                  const dy = e.target.y() / PX_PER_M;
                  e.target.position({ x: 0, y: 0 });
                  if (Math.abs(dx) > 0.05 || Math.abs(dy) > 0.05) {
                    onMoveRoom(room.id, Number(dx.toFixed(2)), Number(dy.toFixed(2)));
                  }
                }}
              >
                <Line
                  points={pts}
                  closed
                  fill={room.color_hex || "#334155"}
                  opacity={0.35}
                  stroke={isSelected ? "#38bdf8" : "#94a3b8"}
                  strokeWidth={isSelected ? 3 : 1.5}
                />
                <Text
                  x={cx - 45}
                  y={cy - 10}
                  width={90}
                  align="center"
                  text={`${room.name}${room.urgent_count > 0 ? ` ⚠️${room.urgent_count}` : ""}`}
                  fontSize={13}
                  fontStyle="bold"
                  fill="#f8fafc"
                  listening={false}
                />
              </Group>
            );
          })}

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
                  x={fx}
                  y={fy}
                  rotation={f.rotation_deg}
                  draggable
                  onTap={(e) => {
                    e.cancelBubble = true;
                    onSelectFurniture(room.id, f.id);
                  }}
                  onClick={(e) => {
                    e.cancelBubble = true;
                    onSelectFurniture(room.id, f.id);
                  }}
                  onDragEnd={(e) => {
                    e.cancelBubble = true;
                    const nx = Number((e.target.x() / PX_PER_M).toFixed(2));
                    const ny = Number((e.target.y() / PX_PER_M).toFixed(2));
                    onMoveFurniture(room.id, f.id, nx, ny);
                  }}
                >
                  <Rect
                    offsetX={fw / 2}
                    offsetY={fd / 2}
                    width={fw}
                    height={fd}
                    cornerRadius={5}
                    fill={isSelected ? "#0284c7" : f.urgent_count > 0 ? "#b45309" : f.color_hex || "#475569"}
                    stroke={isSelected ? "#fbbf24" : "#e2e8f0"}
                    strokeWidth={isSelected ? 3 : 1.2}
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
        </Layer>
      </Stage>
    </div>
  );
}
