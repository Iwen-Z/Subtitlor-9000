/** @type {import('tailwindcss').Config} */
export default {
  content: ['./frontend/index.html', './frontend/src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        workbench: {
          bg: '#F5F5F7',
          panel: '#FFFFFF',
          input: '#FBFBFD',
          text: '#1D1D1F',
          muted: '#6E6E73',
          blue: '#0071E3',
          green: '#248A3D',
          orange: '#BF5B00',
          red: '#D70015',
          console: '#111318',
          consoleText: '#D7E1F5',
        },
      },
      fontFamily: {
        sans: ['-apple-system', 'BlinkMacSystemFont', 'SF Pro Text', 'SF Pro Display', 'Inter', 'system-ui', 'sans-serif'],
        mono: ['ui-monospace', 'SFMono-Regular', 'Menlo', 'Consolas', 'monospace'],
      },
      boxShadow: {
        panel: '0 10px 28px rgba(0, 0, 0, 0.05)',
      },
    },
  },
  plugins: [],
};
