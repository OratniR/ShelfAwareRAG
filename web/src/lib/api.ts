import type { AnalysisJob, HomeTree, SearchHit, SummaryItem } from "./types";

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`API ${res.status}: ${text || res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export async function measurePingRttMs(): Promise<number> {
  const t0 = performance.now();
  try {
    await fetch("/api/v1/ping", { cache: "no-store" });
    return Math.round(performance.now() - t0);
  } catch {
    return 999;
  }
}

export function fetchHomeTree(): Promise<HomeTree> {
  return apiFetch<HomeTree>("/api/v1/spaces/tree");
}

export function saveFloorLayout(
  floorId: string,
  payload: {
    expected_version?: number;
    width_m?: number;
    depth_m?: number;
    rooms: unknown[];
  }
): Promise<HomeTree> {
  return apiFetch<HomeTree>(`/api/v1/spaces/floors/${floorId}/layout`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function createFloorApi(payload: { name: string; level_order: number; width_m?: number; depth_m?: number }) {
  return apiFetch("/api/v1/spaces/floors", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function deleteFloorApi(floorId: string) {
  return apiFetch(`/api/v1/spaces/floors/${floorId}`, { method: "DELETE" });
}

export function createFurnitureApi(payload: {
  room_id: string;
  name: string;
  furniture_type?: string;
  width_m?: number;
  depth_m?: number;
  height_m?: number;
}) {
  return apiFetch<{ id: string; name: string; room_id: string; compartments: { id: string; name: string }[] }>(
    "/api/v1/spaces/furniture",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
}

export function createCompartmentApi(payload: {
  furniture_id: string;
  name: string;
  level_index?: number;
  relative_z_ratio?: number;
}) {
  return apiFetch<{ id: string; name: string; furniture_id: string; level_index: number; relative_z_ratio: number }>(
    "/api/v1/spaces/compartments",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }
  );
}

export function fetchPhotoDetail(snapshotId: string) {
  return apiFetch<{
    snapshot: { id: string; image_url: string; thumb_url: string };
    items: SearchHit[];
    annotations: { id: string; label_text: string; geometry: { xmin: number; ymin: number; xmax: number; ymax: number } }[];
  }>(`/api/v1/photos/${snapshotId}`);
}

export async function uploadFloorplanJob(
  floorId: string,
  file: File,
  opts: { hint?: string; localOnly?: boolean } = {}
): Promise<{ job_id: string; status: string; floorplan_url: string }> {
  const fd = new FormData();
  fd.append("file", file);
  if (opts.hint) fd.append("hint", opts.hint);
  fd.append("local_only", opts.localOnly ? "true" : "false");
  return apiFetch(`/api/v1/spaces/floors/${floorId}/floorplan-jobs`, {
    method: "POST",
    body: fd,
  });
}

export async function uploadPhotoJob(
  file: File | Blob,
  filename: string,
  opts: { roomId?: string; furnitureId?: string; compartmentId?: string; localOnly?: boolean } = {}
): Promise<{ job_id: string; snapshot_id: string; status: string; image_url: string }> {
  const fd = new FormData();
  fd.append("file", file, filename);
  if (opts.roomId) fd.append("room_id", opts.roomId);
  if (opts.furnitureId) fd.append("furniture_id", opts.furnitureId);
  if (opts.compartmentId) fd.append("compartment_id", opts.compartmentId);
  fd.append("local_only", opts.localOnly ? "true" : "false");
  return apiFetch("/api/v1/photos/jobs", {
    method: "POST",
    body: fd,
  });
}

export function fetchJob(jobId: string): Promise<AnalysisJob> {
  return apiFetch<AnalysisJob>(`/api/v1/jobs/${jobId}`);
}

export function commitPhotoItems(
  snapshotId: string,
  payload: unknown,
  idempotencyKey: string
): Promise<{ snapshot_id: string; saved_items: unknown[]; saved_annotations: unknown[]; consumed_items: string[] }> {
  return apiFetch(`/api/v1/photos/${snapshotId}/commit`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify(payload),
  });
}

export function fetchInventorySummary(): Promise<{ urgent: SummaryItem[]; items: SummaryItem[]; total: number }> {
  return apiFetch("/api/v1/items/summary");
}

export function createManualItem(payload: Record<string, unknown>) {
  return apiFetch("/api/v1/items", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function patchItem(itemId: string, payload: Record<string, unknown>) {
  return apiFetch(`/api/v1/items/${itemId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
}

export function adjustItemQuantity(itemId: string, delta: number) {
  return apiFetch<{ status: string; item: SummaryItem | null }>(`/api/v1/items/${itemId}/quantity`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ delta }),
  });
}

export function deleteItem(itemId: string) {
  return apiFetch(`/api/v1/items/${itemId}`, { method: "DELETE" });
}

export function searchInventory(params: {
  q?: string;
  category?: string;
  room_id?: string;
  furniture_id?: string;
  expiring_within_days?: number;
  unplaced_only?: boolean;
}): Promise<{ query: string; results: SearchHit[]; total: number }> {
  const sp = new URLSearchParams();
  if (params.q) sp.set("q", params.q);
  if (params.category) sp.set("category", params.category);
  if (params.room_id) sp.set("room_id", params.room_id);
  if (params.furniture_id) sp.set("furniture_id", params.furniture_id);
  if (params.expiring_within_days !== undefined) sp.set("expiring_within_days", String(params.expiring_within_days));
  if (params.unplaced_only) sp.set("unplaced_only", "true");
  return apiFetch(`/api/v1/search?${sp.toString()}`);
}

export function searchByImage(file: File): Promise<{ extracted: Record<string, unknown>; results: SearchHit[] }> {
  const fd = new FormData();
  fd.append("file", file);
  return apiFetch("/api/v1/search/by-image", { method: "POST", body: fd });
}

export function fetchVlmStatus(): Promise<{
  vlm: {
    primary_configured: boolean;
    primary_api_base: string;
    active_model: string;
    available_vision_models: string[];
    primary_daily_used: number;
    primary_daily_limit: number;
    fallback_configured: boolean;
    fallback_model: string | null;
    fallback_daily_used: number;
    fallback_daily_limit: number;
  };
  brave_monthly_used: number;
  brave_monthly_limit: number;
  notion_active: boolean;
}> {
  return apiFetch("/api/v1/settings/vlm-status");
}
