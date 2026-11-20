import type { NextConfig } from "next";

// FastAPI is reached through this origin, so phones on the LAN only need this port.
const apiOrigin = (process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8080").replace(/\/$/, "");
const extraDevOrigins = (process.env.ALLOWED_DEV_ORIGINS ?? "").split(",").map((item) => item.trim()).filter(Boolean);

const nextConfig: NextConfig = {
  reactStrictMode: true,
  transpilePackages: ["@queuebrew/shared"],
  allowedDevOrigins: ["localhost", "127.0.0.1", ...extraDevOrigins],
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${apiOrigin}/api/:path*` }];
  },
};

export default nextConfig;
