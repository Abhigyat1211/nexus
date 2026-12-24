const host = process.env.VITE_RENDER_HOST
if (!/^[a-z0-9-]+\.onrender\.com$/.test(host)) throw new Error('Set VITE_RENDER_HOST to the Render hostname')

// Forward API cookies on the frontend origin and let React Router handle page reloads.
export const config = {
  framework: 'vite',
  rewrites: [
    { source: '/api/:path*', destination: 'https://' + host + '/api/:path*' },
    { source: '/(.*)', destination: '/index.html' },
  ],
}
