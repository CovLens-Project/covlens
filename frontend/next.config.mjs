/** @type {import('next').NextConfig} */
const nextConfig = {
  transpilePackages: ["@covlens/contracts"],
  // Next only inlines NEXT_PUBLIC_* values that are defined at build time. Defining it as ""
  // when unset lets the mock-mode import() be dropped from production bundles.
  env: { NEXT_PUBLIC_API_MOCKING: process.env.NEXT_PUBLIC_API_MOCKING ?? "" },
};

export default nextConfig;
