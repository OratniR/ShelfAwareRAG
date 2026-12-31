import type { MetadataRoute } from "next";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "ShelfAware Digital Twin",
    short_name: "ShelfAware",
    description: "自宅デジタルツイン＆視覚在庫検索システム",
    start_url: "/",
    display: "standalone",
    background_color: "#0f172a",
    theme_color: "#0f172a",
    orientation: "portrait",
    shortcuts: [
      {
        name: "在庫・期限チェック（軽量）",
        short_name: "在庫チェック",
        url: "/?mode=lite",
      },
      {
        name: "デジタルツイン空間マップ",
        short_name: "空間マップ",
        url: "/?mode=full",
      },
    ],
  };
}
