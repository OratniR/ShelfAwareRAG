export interface BBoxNorm {
  xmin: number;
  ymin: number;
  xmax: number;
  ymax: number;
}

export interface SnapshotInfo {
  id: string;
  room_id: string | null;
  furniture_id: string | null;
  compartment_id: string | null;
  image_path: string;
  thumb_path: string;
  image_url?: string;
  thumb_url?: string;
  orig_width_px: number;
  orig_height_px: number;
  is_cloud_analyzed: number;
  captured_at: string;
}

export interface CompartmentNode {
  id: string;
  furniture_id: string;
  name: string;
  level_index: number;
  relative_z_ratio: number;
  item_count: number;
  urgent_count: number;
  latest_snapshot: SnapshotInfo | null;
}

export interface FurnitureNode {
  id: string;
  room_id: string;
  name: string;
  furniture_type: string;
  aliases: string[];
  x_m: number;
  y_m: number;
  width_m: number;
  depth_m: number;
  height_m: number;
  elevation_m: number;
  rotation_deg: number;
  color_hex: string;
  item_count: number;
  urgent_count: number;
  compartments: CompartmentNode[];
  latest_snapshot: SnapshotInfo | null;
}

export interface RoomNode {
  id: string;
  floor_id: string;
  name: string;
  room_type: string;
  aliases: string[];
  polygon: [number, number][];
  wall_height_m: number;
  color_hex: string;
  item_count: number;
  urgent_count: number;
  furniture: FurnitureNode[];
}

export interface FloorNode {
  id: string;
  name: string;
  level_order: number;
  floorplan_image_path: string | null;
  width_m: number;
  depth_m: number;
  px_per_meter: number;
  version: number;
  rooms: RoomNode[];
}

export interface HomeTree {
  floors: FloorNode[];
  unplaced_item_count: number;
}

export interface SearchHit {
  result_type: "item" | "annotation";
  id: string;
  name: string;
  category: string;
  aliases?: string[];
  visual_desc?: string;
  notes?: string;
  quantity: number;
  quantity_unit: string;
  location_path: string;
  legacy_location?: string;
  floor_id: string | null;
  room_id: string | null;
  furniture_id: string | null;
  compartment_id: string | null;
  comp_z_ratio: number | null;
  snapshot_id: string | null;
  snapshot_url: string | null;
  snapshot_thumb_url: string | null;
  crop_thumb_url: string | null;
  bboxes: BBoxNorm[];
  pin_x: number | null;
  pin_y: number | null;
  expiry_date: string | null;
  expiry_kind: "best_before" | "use_by" | "unknown";
  days_left?: number | null;
  is_urgent: boolean;
  is_estimated?: number;
  version?: number;
  score: number;
  match_type: string;
}

export interface SummaryItem {
  id: string;
  name: string;
  category: string;
  quantity: number;
  quantity_unit: string;
  location_path: string;
  room_id: string | null;
  furniture_id: string | null;
  compartment_id: string | null;
  crop_thumb_url: string | null;
  expiry_date: string | null;
  expiry_kind: "best_before" | "use_by" | "unknown";
  days_left: number | null;
  is_urgent: boolean;
  is_estimated: number;
  version: number;
}

export interface DetectedDraftItem {
  name: string;
  category: string;
  aliases: string[];
  visual_desc: string;
  bboxes: BBoxNorm[];
  pin_x: number;
  pin_y: number;
  is_food: boolean;
  expiry_date: string | null;
  expiry_kind: "best_before" | "use_by" | "unknown";
  expiry_needs_confirmation?: boolean;
  quantity: number;
  quantity_unit?: string;
}

export interface PhotoAnnotationDraft {
  id?: string;
  label_text: string;
  geometry: BBoxNorm;
  annotation_type: "zone_box" | "freehand" | "label_note";
  color_hex: string;
}

export interface AnalysisJob {
  id: string;
  job_type: string;
  status: "queued" | "running" | "succeeded" | "failed";
  snapshot_id: string | null;
  floor_id: string | null;
  image_url?: string;
  thumb_url?: string;
  result: Record<string, unknown> | null;
  error_detail: string | null;
}
