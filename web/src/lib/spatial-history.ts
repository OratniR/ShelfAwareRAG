import { useCallback, useRef, useState } from "react";
import type { FloorNode } from "./types";

const MAX_HISTORY = 20;

export function useFloorHistory() {
  const pastRef = useRef<FloorNode[]>([]);
  const futureRef = useRef<FloorNode[]>([]);
  const [, setTick] = useState(0);

  const pushSnapshot = useCallback((snapshot: FloorNode) => {
    const cloned = structuredClone(snapshot);
    pastRef.current = [...pastRef.current.slice(-(MAX_HISTORY - 1)), cloned];
    futureRef.current = [];
    setTick((t) => t + 1);
  }, []);

  const undo = useCallback((current: FloorNode): FloorNode | null => {
    if (pastRef.current.length === 0) return null;
    const prev = pastRef.current[pastRef.current.length - 1];
    pastRef.current = pastRef.current.slice(0, -1);
    futureRef.current = [...futureRef.current, structuredClone(current)];
    setTick((t) => t + 1);
    return prev;
  }, []);

  const redo = useCallback((current: FloorNode): FloorNode | null => {
    if (futureRef.current.length === 0) return null;
    const next = futureRef.current[futureRef.current.length - 1];
    futureRef.current = futureRef.current.slice(0, -1);
    pastRef.current = [...pastRef.current, structuredClone(current)];
    setTick((t) => t + 1);
    return next;
  }, []);

  const clear = useCallback(() => {
    pastRef.current = [];
    futureRef.current = [];
    setTick((t) => t + 1);
  }, []);

  return {
    pushSnapshot,
    undo,
    redo,
    clear,
    canUndo: pastRef.current.length > 0,
    canRedo: futureRef.current.length > 0,
  };
}
