// The bundled fonts come as woff2 with an older woff copy beside each. Every browser the UI's build target supports
// reads woff2, so the woff copies would only make the package bigger: this drops them from the font stylesheets.
import type { Plugin } from "vite";

const LEGACY = /,\s*url\([^)]*\.woff\)\s*format\((["'])woff\1\)/g;

/** `css` without its woff copies. A font face that has no woff2 is an error, never a missing font. */
export function withoutLegacyWoff(css: string, source: string): string {
  const slim = css.replace(LEGACY, "");
  for (const face of slim.split("@font-face").slice(1)) {
    if (!/\.woff2\)/.test(face)) throw new Error(`${source}: a font face has no woff2 file`);
  }
  return slim;
}

export function woff2Only(): Plugin {
  return {
    name: "hercules-woff2-only",
    enforce: "pre",
    transform(code, id) {
      const path = id.split("?")[0].replace(/\\/g, "/");
      return path.includes("/@fontsource/") && path.endsWith(".css") ? { code: withoutLegacyWoff(code, path), map: null } : undefined;
    },
  };
}
