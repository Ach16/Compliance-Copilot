/** @type {import('next').NextConfig} */
const rawBackend = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
const normalizedBackend = (rawBackend && !rawBackend.startsWith('http://') && !rawBackend.startsWith('https://'))
  ? `https://${rawBackend}`
  : rawBackend;
const backendUrl = (normalizedBackend || 'http://localhost:8000').replace(/\/+$/, '');

const nextConfig = {
  reactStrictMode: true,
  async rewrites() {
    return [
      {
        source: '/api/:path*',
        destination: `${backendUrl.replace(/\/+$/, '')}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
