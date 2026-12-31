"use client";

import { create } from "zustand";
import type { HomeTree, SearchHit } from "./types";

export type AppTab = "inventory" | "search" | "map" | "capture" | "settings";
export type NetworkModePref = "auto" | "full" | "lite";

interface AppStore {
  activeTab: AppTab;
  setActiveTab: (tab: AppTab) => void;

  modePref: NetworkModePref;
  setModePref: (pref: NetworkModePref) => void;
  lastPingMs: number | null;
  setLastPingMs: (ms: number) => void;

  homeTree: HomeTree | null;
  setHomeTree: (tree: HomeTree) => void;

  focusedHit: SearchHit | null;
  setFocusedHit: (hit: SearchHit | null) => void;

  selectedRoomId: string | null;
  selectedFurnitureId: string | null;
  selectedCompartmentId: string | null;
  setSelection: (roomId: string | null, furnitureId: string | null, compartmentId?: string | null) => void;

  jumpToVisualLocation: (hit: SearchHit) => void;
}

export const useAppStore = create<AppStore>((set) => ({
  activeTab: "inventory",
  setActiveTab: (activeTab) => set({ activeTab }),

  modePref: "auto",
  setModePref: (modePref) => {
    if (typeof window !== "undefined") {
      window.localStorage.setItem("shelfaware_mode_pref", modePref);
    }
    set({ modePref });
  },
  lastPingMs: null,
  setLastPingMs: (lastPingMs) => set({ lastPingMs }),

  homeTree: null,
  setHomeTree: (homeTree) => set({ homeTree }),

  focusedHit: null,
  setFocusedHit: (focusedHit) => set({ focusedHit }),

  selectedRoomId: null,
  selectedFurnitureId: null,
  selectedCompartmentId: null,
  setSelection: (selectedRoomId, selectedFurnitureId, selectedCompartmentId = null) =>
    set({ selectedRoomId, selectedFurnitureId, selectedCompartmentId }),

  jumpToVisualLocation: (hit) =>
    set({
      focusedHit: hit,
      selectedRoomId: hit.room_id,
      selectedFurnitureId: hit.furniture_id,
      selectedCompartmentId: hit.compartment_id,
      activeTab: "map",
    }),
}));
