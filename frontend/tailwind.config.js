/** @type {import('tailwindcss').Config} */
const accent = () => `rgb(var(--accent-rgb) / <alpha-value>)`

export default {
  content: [
    './index.html',
    './src/**/*.{js,ts,jsx,tsx}',
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Inter', '-apple-system', 'BlinkMacSystemFont', 'SF Pro Text', 'Segoe UI', 'sans-serif'],
        mono: ['JetBrains Mono', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
      colors: {
        accent: accent(),
        violet: {
          400: accent(),
          500: accent(),
          600: accent(),
          700: accent(),
        },
      },
      backdropBlur: {
        '2xl': '40px',
      },
      boxShadow: {
        'glass-window': '0 40px 100px -20px rgba(0, 0, 0, 0.72), inset 0 1px 0 0 rgba(255, 255, 255, 0.16)',
        'glass-card': '0 18px 40px -12px rgba(0, 0, 0, 0.45), inset 0 1px 0 0 rgba(255, 255, 255, 0.14)',
        'glass-pill': '0 10px 30px -8px rgba(0, 0, 0, 0.48), inset 0 1px 0 0 rgba(255, 255, 255, 0.18)',
      },
    },
  },
  plugins: [],
}
