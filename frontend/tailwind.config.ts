import type { Config } from "tailwindcss";
import plugin from "tailwindcss/plugin";

const token = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

const config: Config = {
  content: [
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        canvas: token("canvas"),
        surface: token("surface"),
        inset: token("inset"),
        label: { DEFAULT: token("label"), secondary: token("label-secondary") },
        separator: token("separator"),
        "control-border": token("control-border"),
        accent: { DEFAULT: token("accent"), fill: token("accent-fill") },
        "on-accent": token("on-accent"),
        danger: token("danger"),
        status: {
          open: token("status-open"),
          "in-review": token("status-in-review"),
          planned: token("status-planned"),
          "in-progress": token("status-in-progress"),
          released: token("status-released"),
          "not-planned": token("status-not-planned"),
        },
      },
      fontFamily: {
        sans: [
          "-apple-system",
          "BlinkMacSystemFont",
          '"Hiragino Sans"',
          '"Yu Gothic UI"',
          '"Segoe UI"',
          '"Noto Sans JP"',
          "sans-serif",
        ],
      },
      fontSize: {
        title: ["1.5rem", { lineHeight: "2rem", fontWeight: "700" }],
        headline: ["1.0625rem", { lineHeight: "1.5rem", fontWeight: "600" }],
        body: ["1rem", "1.625rem"],
        subhead: ["0.9375rem", "1.375rem"],
        footnote: ["0.8125rem", "1.25rem"],
        caption: ["0.75rem", "1rem"],
      },
    },
  },
  plugins: [
    plugin(({ addVariant }) => {
      addVariant("pointer-fine", "@media (pointer: fine)");
    }),
  ],
};

export default config;
