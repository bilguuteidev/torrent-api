import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The Dockerfile copies .next/standalone into a slim runtime image, so the
  // build has to emit a self-contained server with its own minimal node_modules.
  output: "standalone",
  reactStrictMode: true,
  poweredByHeader: false,
  images: {
    // Posters and stills are TMDB-hosted absolute URLs; the media API
    // normalizes them into `poster_url` / `still_url` before we ever see them.
    remotePatterns: [{ protocol: "https", hostname: "image.tmdb.org", pathname: "/t/p/**" }],
  },
};

export default nextConfig;
