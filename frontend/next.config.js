/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  experimental: {
    // SSE responses must not be buffered.
    // Next 15 already supports streaming responses by default; nothing extra needed.
  },
};

module.exports = nextConfig;
