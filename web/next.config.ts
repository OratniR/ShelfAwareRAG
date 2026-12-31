import type { NextConfig } from "next";

const apiOrigin = process.env.API_INTERNAL_URL || "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  output: "standalone",
  transpilePackages: ["three"],
  images: {
    unoptimized: true,
  },
  webpack: (config) => {
    config.externals = [...(config.externals || []), { canvas: "canvas" }];
    return config;
  },
  async rewrites() {
    // In local dev without Caddy, proxy /api/*, /dispatch, and /media/* to FastAPI
    return [
      { source: "/api/:path*", destination: `${apiOrigin}/api/:path*` },
      { source: "/dispatch", destination: `${apiOrigin}/dispatch` },
      { source: "/media/:path*", destination: `${apiOrigin}/media/:path*` },
    ];
  },
};

export default nextConfig;
