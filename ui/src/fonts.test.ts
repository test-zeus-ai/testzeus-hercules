import { describe, expect, it } from "vitest";
import { withoutLegacyWoff } from "../fonts";

// As @fontsource writes them.
const face = (subset: string, range = "") => `/* ${subset} */
@font-face {
  font-family: 'Inter';
  font-style: normal;
  font-display: swap;
  font-weight: 400;
  src: url(./files/${subset}.woff2) format('woff2'), url(./files/${subset}.woff) format('woff');${range}
}
`;

describe("bundled fonts", () => {
  it("drops only the woff copies", () => {
    const css = face("inter-latin-400-normal") + face("inter-latin-ext-400-normal", "\n  unicode-range: U+0100-02BA;");
    expect(withoutLegacyWoff(css, "x.css")).toBe(css.replace(/, url\(\S+\.woff\) format\('woff'\)/g, ""));
    expect(withoutLegacyWoff(css, "x.css").match(/\.woff2\)/g)).toHaveLength(2);
  });

  it("leaves a stylesheet without woff copies as it is", () => {
    const css = "@font-face { src: url(a.woff2) format('woff2'); }\n.a { color: red; }";
    expect(withoutLegacyWoff(css, "x.css")).toBe(css);
  });

  it("refuses a face that only has a woff file, so no font can go missing", () => {
    expect(() => withoutLegacyWoff(`${face("ok")}@font-face { src: url(./x.woff) format('woff'); }`, "x.css")).toThrow("x.css: a font face has no woff2 file");
  });
});
