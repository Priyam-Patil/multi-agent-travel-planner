import type { NextConfig } from 'next';
const nextConfig: NextConfig = {
  distDir: process.env.NEXT_BUILD_DIR || '.next',
  poweredByHeader: false,
  agentRules: false,
  experimental: { agentUpgrade: false },
};
export default nextConfig;
