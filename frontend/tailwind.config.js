/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        geo: {
          bg: '#f8fafc',
          panel: '#ffffff',
          border: '#e2e8f0',
          accent: '#0f766e',
          accentSoft: '#ccfbf1',
          blue: '#0284c7',
        },
      },
    },
  },
  plugins: [],
}
