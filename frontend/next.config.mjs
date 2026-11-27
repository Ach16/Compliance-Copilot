/** @type {import('next').NextConfig} */
const rawBackend = process.env.BACKEND_URL || process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

function normalizeBackendUrl(raw) {
  if (!raw) return 'http://localhost:8000';
  const trimmed = raw.trim().replace(/\/+$/, '');
  if (trimmed.startsWith('http://') || trimmed.startsWith('https://')) {
    return trimmed;
  }
  const hostPart = trimmed.split('/')[0].split(':')[0];
  if (!hostPart.includes('.') || hostPart.endsWith('.internal') || hostPart === 'localhost') {
    return `http://${trimmed}`;
  }
  return `https://${trimmed}`;
}

const backendUrl = normalizeBackendUrl(rawBackend);

const nextConfig = {
  reactStrictMode: true,
  experimental: {
    proxyTimeout: 600000,
  },
  async rewrites() {
    return [
      {
        source: '/api/:path*',
        destination: `${backendUrl}/api/:path*`,
      },
    ];
  },
};

export default nextConfig;
