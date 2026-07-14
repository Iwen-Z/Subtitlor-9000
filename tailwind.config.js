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
          red: '#D70015',
          source: '#424245',
          console: '#111318',
          consoleText: '#D7E1F5',
        },
      },
      boxShadow: {
        panel: '0 10px 28px rgba(0, 0, 0, 0.05)',
      },
    },
  },
  plugins: [],
};
