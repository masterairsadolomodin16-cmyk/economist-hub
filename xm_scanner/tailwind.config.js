/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ["./templates/**/*.html", "./static/**/*.js"],
  theme: {
    extend: {
      colors: {
        ink: "#0b1120",
        panel: "#0f172a",
        panel2: "#111c31",
        line: "rgba(148,163,184,0.16)",
        muted: "#94a3b8",
        teal: "#2dd4bf",
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};
