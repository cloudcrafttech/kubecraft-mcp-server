/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // KubeCraft brand palette — navy / cyan accent / slate ink
        kubecraft: {
          navy:    "#0c1830",
          ink:     "#0f172a",
          steel:   "#475569",
          slate:   "#64748b",
          fog:     "#f1f5f9",
          mist:    "#e2e8f0",
          accent:  "#1FBFBC",   // brand cyan
          glow:    "#50e3c2",
          warning: "#f59e0b",
          danger:  "#dc2626",
          success: "#10b981",
        },
      },
      fontFamily: {
        sans: [
          "system-ui", "-apple-system", "Segoe UI", "Roboto",
          "Helvetica Neue", "Arial", "sans-serif",
        ],
        mono: [
          "ui-monospace", "SFMono-Regular", "Menlo", "Monaco",
          "Consolas", "Liberation Mono", "monospace",
        ],
        display: ["system-ui", "-apple-system", "Segoe UI", "sans-serif"],
      },
      fontSize: {
        "2xs": "0.6875rem",
      },
    },
  },
  plugins: [],
};
