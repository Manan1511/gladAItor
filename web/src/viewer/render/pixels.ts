export type Pen = CanvasRenderingContext2D;
export const gold = "#ffd67a",
  ivory = "#fff2d3",
  ink = "#21131a";
export const red = "#ff7050",
  blue = "#77ccff";

// Five columns per glyph, top pixel in the low bit. Rendering to the logical
// canvas keeps lettering crisp and independent of OS fonts and load timing.
const alphabet: Record<string, string> = {
  A: "7e1111117e",
  B: "7f49494936",
  C: "3e41414122",
  D: "7f4141221c",
  E: "7f49494941",
  F: "7f09090901",
  G: "3e4141497a",
  H: "7f0808087f",
  I: "00417f4100",
  J: "2040413f01",
  K: "7f08142241",
  L: "7f40404040",
  M: "7f020c027f",
  N: "7f0408107f",
  O: "3e4141413e",
  P: "7f09090906",
  Q: "3e4151215e",
  R: "7f09192946",
  S: "4649494931",
  T: "01017f0101",
  U: "3f4040403f",
  V: "1f2040201f",
  W: "7f2018207f",
  X: "6314081463",
  Y: "0304780403",
  Z: "6151494543",
  "0": "3e5149453e",
  "1": "00427f4000",
  "2": "6251494946",
  "3": "2241494936",
  "4": "1814127f10",
  "5": "2745454539",
  "6": "3e49494932",
  "7": "0161110907",
  "8": "3649494936",
  "9": "264949493e",
  "-": "0808080808",
  "+": "08083e0808",
  "/": "6010080403",
  "!": "00005f0000",
  "?": "0201510906",
  ".": "0000606000",
  ":": "0036360000",
  "'": "0000030000",
  _: "4040404040",
  " ": "0000000000",
  "%": "2310080462",
  "(": "001c224100",
  ")": "0041221c00",
  "|": "00007f0000",
  ",": "0080600000",
};

const letters = new Map(
  Object.entries(alphabet).map(([key, hex]) => {
    const dots: number[] = [];
    for (let x = 0; x < 5; x++) {
      const bits = Number.parseInt(hex.slice(x * 2, x * 2 + 2), 16);
      for (let y = 0; y < 7; y++) if (bits & (1 << y)) dots.push(8 * x + y);
    }
    return [key, dots];
  }),
);

export function shorten(value: string, max: number) {
  return value.length <= max ? value : value.slice(0, max - 2) + "..";
}
export function text(
  ctx: Pen,
  value: string,
  x: number,
  y: number,
  color = ivory,
  scale = 1,
  center = false,
) {
  const label = value.toUpperCase();
  let left = Math.round(x - (center ? ((label.length * 6 - 1) * scale) / 2 : 0));
  const top = Math.round(y);
  ctx.fillStyle = color;
  for (const char of label) {
    const dots = letters.get(char);
    if (dots) {
      for (const n of dots)
        ctx.fillRect(left + (n >> 3) * scale, top + (n % 8) * scale, scale, scale);
    } else {
      // Preserve international team names when a glyph isn't in the bitmap alphabet.
      ctx.font = String(8 * scale) + "px sans-serif";
      ctx.fillText(char, left, top + 7 * scale, 6 * scale);
    }
    left += 6 * scale;
  }
}
export function panel(ctx: Pen, x: number, y: number, w: number, h: number, edge = "#c88b43") {
  ctx.fillStyle = ink;
  ctx.fillRect(x + 2, y, w - 4, h + 2);
  ctx.fillRect(x, y + 2, w, h - 2);
  ctx.fillStyle = edge;
  ctx.fillRect(x + 2, y + 1, w - 4, h - 2);
  ctx.fillRect(x + 1, y + 2, w - 2, h - 4);
  ctx.fillStyle = "#321e20";
  ctx.fillRect(x + 2, y + 2, w - 4, h - 4);
  ctx.fillStyle = "#45282a";
  ctx.fillRect(x + 3, y + 3, w - 6, 2);
  ctx.fillStyle = gold;
  for (const dx of [3, w - 5]) for (const dy of [3, h - 5]) ctx.fillRect(x + dx, y + dy, 2, 2);
}

// Addressable noise keeps particles identical after a seek or live catch-up.
export function noise(seed: number, index: number) {
  let n = Math.imul(seed ^ Math.imul(index + 1, 0x9e3779b1), 0x45d9f3b);
  n = Math.imul(n ^ (n >>> 16), 0x45d9f3b);
  return ((n ^ (n >>> 16)) >>> 0) / 4294967296;
}
