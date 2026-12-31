"use client";

import dynamic from "next/dynamic";
import { useEffect } from "react";
import { Camera, Home, Package, Search, Settings } from "lucide-react";
import InventoryView from "@/components/inventory/InventoryView";
import PhotoPinAnnotator from "@/components/photo/PhotoPinAnnotator";
import SearchView from "@/components/search/SearchView";
import SettingsView from "@/components/settings/SettingsView";
import { measurePingRttMs, searchInventory } from "@/lib/api";
import { type AppTab, type NetworkModePref, useAppStore } from "@/lib/store";

// Strict lazy loading: Three.js and Konva are NEVER included in initial lightweight bundle (F-30)
const SpatialMapView = dynamic(() => import("@/components/twin/SpatialMapView"), {
  ssr: false,
  loading: () => (
    <div className="flex h-[70dvh] items-center justify-center text-sm text-slate-400">
      デジタルツイン空間を読み込み中...
    </div>
  ),
});

export default function HomePage() {
  const { activeTab, setActiveTab, modePref, setModePref, lastPingMs, setLastPingMs, jumpToVisualLocation } =
    useAppStore();

  useEffect(() => {
    // Register Service Worker for fast App Shell caching
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => undefined);
    }

    const params = new URLSearchParams(window.location.search);
    const urlMode = params.get("mode");
    const focusItem = params.get("focusItem");
    const savedPref = (window.localStorage.getItem("shelfaware_mode_pref") as NetworkModePref | null) || "auto";
    setModePref(savedPref);

    if (focusItem) {
      searchInventory({ q: "" }).then((res) => {
        const hit = res.results.find((r) => r.id === focusItem);
        if (hit) jumpToVisualLocation(hit);
      });
      return;
    }

    if (urlMode === "lite" || savedPref === "lite") {
      setActiveTab("inventory");
      return;
    }
    if (urlMode === "full" || savedPref === "full") {
      setActiveTab("map");
      return;
    }

    // F-29: iOS-compatible RTT probe (no navigator.connection)
    measurePingRttMs().then((rtt) => {
      setLastPingMs(rtt);
      if (rtt < 25) {
        setActiveTab("map");
      } else {
        setActiveTab("inventory");
      }
    });
  }, [jumpToVisualLocation, setActiveTab, setLastPingMs, setModePref]);

  const navItems: { id: AppTab; label: string; icon: React.ReactNode }[] = [
    { id: "inventory", label: "在庫・期限", icon: <Package className="h-5 w-5" /> },
    { id: "search", label: "視覚検索", icon: <Search className="h-5 w-5" /> },
    { id: "capture", label: "写真登録", icon: <Camera className="h-5 w-5" /> },
    { id: "map", label: "空間マップ", icon: <Home className="h-5 w-5" /> },
    { id: "settings", label: "設定", icon: <Settings className="h-5 w-5" /> },
  ];

  return (
    <div className="flex min-h-dvh flex-col bg-slate-950 text-slate-100">
      {/* Compact Top Header */}
      <header className="safe-pt sticky top-0 z-30 flex items-center justify-between border-b border-slate-800/80 bg-slate-950/90 px-4 py-2.5 backdrop-blur">
        <div className="flex items-center gap-2">
          <span className="text-lg">🏠</span>
          <span className="text-sm font-extrabold tracking-tight text-white">ShelfAware</span>
          <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[10px] font-medium text-sky-300">
            v2 Twin
          </span>
        </div>
        <button
          onClick={() => setActiveTab(activeTab === "map" ? "inventory" : "map")}
          className="rounded-full border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-semibold text-slate-300"
        >
          {activeTab === "map" ? "🛒 軽量一覧へ" : "🧊 空間マップへ"}
          {lastPingMs !== null ? ` (${lastPingMs}ms)` : ""}
        </button>
      </header>

      {/* Active View */}
      <main className="flex-1">
        {activeTab === "inventory" && <InventoryView />}
        {activeTab === "search" && <SearchView />}
        {activeTab === "capture" && <PhotoPinAnnotator />}
        {activeTab === "map" && <SpatialMapView />}
        {activeTab === "settings" && <SettingsView />}
      </main>

      {/* Mobile Bottom Tab Bar */}
      <nav className="safe-pb fixed inset-x-0 bottom-0 z-40 border-t border-slate-800 bg-slate-950/95 backdrop-blur">
        <div className="mx-auto grid max-w-2xl grid-cols-5">
          {navItems.map((item) => {
            const active = activeTab === item.id;
            const isCapture = item.id === "capture";
            return (
              <button
                key={item.id}
                onClick={() => setActiveTab(item.id)}
                className={`flex flex-col items-center justify-center py-2 text-[10px] font-semibold transition ${
                  isCapture
                    ? "text-sky-400"
                    : active
                      ? "text-sky-400"
                      : "text-slate-400 hover:text-slate-200"
                }`}
              >
                <div
                  className={
                    isCapture
                      ? "mb-0.5 flex h-9 w-9 items-center justify-center rounded-full bg-sky-500 text-slate-950 shadow-lg shadow-sky-500/30"
                      : "mb-0.5"
                  }
                >
                  {item.icon}
                </div>
                <span>{item.label}</span>
              </button>
            );
          })}
        </div>
      </nav>
    </div>
  );
}
