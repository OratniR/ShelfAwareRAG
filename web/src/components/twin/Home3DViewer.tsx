"use client";

import { useMemo } from "react";
import { Canvas } from "@react-three/fiber";
import { Edges, Html, OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import type { FloorNode, FurnitureNode, RoomNode } from "@/lib/types";

interface Props {
  floor: FloorNode;
  selectedFurnitureId: string | null;
  highlightedZRatio: number | null;
  onSelectFurniture: (roomId: string, furnitureId: string) => void;
}

function RoomMesh({ room, offsetX, offsetZ }: { room: RoomNode; offsetX: number; offsetZ: number }) {
  const { floorGeo, wallSegments, center } = useMemo(() => {
    const pts = room.polygon;
    if (!pts || pts.length < 3) {
      return { floorGeo: null, wallSegments: [], center: [0, 0] as [number, number] };
    }
    const shape = new THREE.Shape();
    shape.moveTo(pts[0][0] - offsetX, -(pts[0][1] - offsetZ));
    for (let i = 1; i < pts.length; i++) {
      shape.lineTo(pts[i][0] - offsetX, -(pts[i][1] - offsetZ));
    }
    shape.closePath();
    const geo = new THREE.ShapeGeometry(shape);

    const segs: { x: number; z: number; len: number; angle: number }[] = [];
    for (let i = 0; i < pts.length; i++) {
      const a = pts[i];
      const b = pts[(i + 1) % pts.length];
      const ax = a[0] - offsetX;
      const az = a[1] - offsetZ;
      const bx = b[0] - offsetX;
      const bz = b[1] - offsetZ;
      const dx = bx - ax;
      const dz = bz - az;
      const len = Math.hypot(dx, dz);
      if (len > 0.05) {
        segs.push({
          x: (ax + bx) / 2,
          z: (az + bz) / 2,
          len,
          angle: -Math.atan2(dz, dx),
        });
      }
    }

    const xs = pts.map((p) => p[0] - offsetX);
    const zs = pts.map((p) => p[1] - offsetZ);
    const cx = (Math.min(...xs) + Math.max(...xs)) / 2;
    const cz = (Math.min(...zs) + Math.max(...zs)) / 2;

    return { floorGeo: geo, wallSegments: segs, center: [cx, cz] as [number, number] };
  }, [room.polygon, offsetX, offsetZ]);

  if (!floorGeo) return null;
  const wallH = Math.min(room.wall_height_m || 2.4, 1.5); // Cutaway dollhouse wall height

  return (
    <group>
      {/* Floor slab */}
      <mesh geometry={floorGeo} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.01, 0]}>
        <meshStandardMaterial color={room.color_hex || "#334155"} roughness={0.85} opacity={0.75} transparent />
      </mesh>

      {/* Translucent cutaway walls so furniture stays visible from any angle */}
      {wallSegments.map((s, idx) => (
        <mesh key={idx} position={[s.x, wallH / 2, s.z]} rotation={[0, s.angle, 0]}>
          <boxGeometry args={[s.len, wallH, 0.08]} />
          <meshStandardMaterial color="#64748b" transparent opacity={0.28} />
          <Edges color="#94a3b8" />
        </mesh>
      ))}

      <Html position={[center[0], 0.08, center[1]]} center distanceFactor={14} style={{ pointerEvents: "none" }}>
        <div className="whitespace-nowrap rounded bg-slate-900/75 px-1.5 py-0.5 text-[10px] font-semibold text-slate-200">
          {room.name}
        </div>
      </Html>
    </group>
  );
}

function FurnitureMesh({
  furn,
  roomId,
  offsetX,
  offsetZ,
  isSelected,
  highlightedZRatio,
  onSelect,
}: {
  furn: FurnitureNode;
  roomId: string;
  offsetX: number;
  offsetZ: number;
  isSelected: boolean;
  highlightedZRatio: number | null;
  onSelect: () => void;
}) {
  const x = furn.x_m - offsetX;
  const z = furn.y_m - offsetZ;
  const y = (furn.elevation_m || 0) + (furn.height_m || 1.2) / 2;
  const rotY = -((furn.rotation_deg || 0) * Math.PI) / 180;

  const baseColor = isSelected
    ? "#38bdf8"
    : furn.urgent_count > 0
      ? "#d97706"
      : furn.furniture_type === "fridge"
        ? "#e2e8f0"
        : furn.color_hex || "#64748b";

  return (
    <group position={[x, y, z]} rotation={[0, rotY, 0]} onClick={(e) => { e.stopPropagation(); onSelect(); }}>
      <mesh>
        <boxGeometry args={[furn.width_m, furn.height_m, furn.depth_m]} />
        <meshStandardMaterial
          color={baseColor}
          emissive={isSelected ? "#0284c7" : "#000000"}
          emissiveIntensity={isSelected ? 0.45 : 0}
          roughness={0.5}
        />
        <Edges color={isSelected ? "#fbbf24" : "#1e293b"} />
      </mesh>

      {/* Highlighted shelf/compartment vertical level beacon */}
      {isSelected && highlightedZRatio !== null && (
        <mesh position={[0, (highlightedZRatio - 0.5) * furn.height_m, 0]}>
          <boxGeometry args={[furn.width_m + 0.08, 0.14, furn.depth_m + 0.08]} />
          <meshStandardMaterial color="#fbbf24" emissive="#f59e0b" emissiveIntensity={1.2} transparent opacity={0.85} />
        </mesh>
      )}

      <Html position={[0, furn.height_m / 2 + 0.22, 0]} center distanceFactor={12} style={{ pointerEvents: "none" }}>
        <div
          className={`whitespace-nowrap rounded-md px-1.5 py-0.5 text-[10px] font-bold shadow ${
            isSelected
              ? "bg-amber-400 text-slate-950"
              : furn.urgent_count > 0
                ? "bg-amber-600 text-white"
                : "bg-slate-900/85 text-white"
          }`}
        >
          {furn.name}
          {furn.item_count > 0 ? ` (${furn.item_count})` : ""}
        </div>
      </Html>
    </group>
  );
}

export default function Home3DViewer({
  floor,
  selectedFurnitureId,
  highlightedZRatio,
  onSelectFurniture,
}: Props) {
  const offsetX = floor.width_m / 2;
  const offsetZ = floor.depth_m / 2;

  return (
    <div className="h-full w-full bg-slate-950">
      <Canvas camera={{ position: [0, 9, 9], fov: 45 }}>
        <color attach="background" args={["#020617"]} />
        <ambientLight intensity={0.7} />
        <directionalLight position={[8, 14, 8]} intensity={1.1} />
        <gridHelper args={[Math.max(floor.width_m, floor.depth_m) + 4, 20, "#1e293b", "#0f172a"]} />

        {floor.rooms.map((room) => (
          <group key={room.id}>
            <RoomMesh room={room} offsetX={offsetX} offsetZ={offsetZ} />
            {room.furniture.map((furn) => (
              <FurnitureMesh
                key={furn.id}
                furn={furn}
                roomId={room.id}
                offsetX={offsetX}
                offsetZ={offsetZ}
                isSelected={furn.id === selectedFurnitureId}
                highlightedZRatio={furn.id === selectedFurnitureId ? highlightedZRatio : null}
                onSelect={() => onSelectFurniture(room.id, furn.id)}
              />
            ))}
          </group>
        ))}

        <OrbitControls makeDefault maxPolarAngle={Math.PI / 2.1} minDistance={3} maxDistance={24} />
      </Canvas>
    </div>
  );
}
