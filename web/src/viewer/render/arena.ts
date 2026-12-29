import geometry from "../../../art/geometry.json";
import { clip, drawGladiator, loadGladiator } from "../sprites";
import type { Scene } from "../replay/timeline";
import type { Start } from "../replay/types";

type Point = [number, number];
const { floor, plate } = geometry;
const [width, height] = plate as Point;
const [tl, tr, br, bl] = [floor.topLeft, floor.topRight, floor.bottomRight, floor.bottomLeft] as [
  Point,
  Point,
  Point,
  Point,
];
// Same unit-square homography as scripts/build_sprites.py.
const dx1 = tr[0] - br[0],
  dx2 = bl[0] - br[0],
  dx3 = tl[0] - tr[0] + br[0] - bl[0];
const dy1 = tr[1] - br[1],
  dy2 = bl[1] - br[1],
  dy3 = tl[1] - tr[1] + br[1] - bl[1];
const det = dx1 * dy2 - dx2 * dy1;
const g = (dx3 * dy2 - dx2 * dy3) / det,
  h = (dx1 * dy3 - dx3 * dy1) / det;
export function project(u: number, v: number): Point {
  const w = g * u + h * v + 1;
  const axis = (i: 0 | 1) => (tl[i] * (1 - u - v) + tr[i] * (1 + g) * u + bl[i] * (1 + h) * v) / w;
  return [axis(0), axis(1)];
}

function context(canvas: HTMLCanvasElement) {
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("Canvas unavailable");
  ctx.imageSmoothingEnabled = false;
  return ctx;
}

function title(word: string) {
  return word.charAt(0).toUpperCase() + word.slice(1);
}
export async function createArena(canvas: HTMLCanvasElement, start: Start) {
  const image = new Image();
  image.src = "/atlas/arena.png";
  const size = start.rules.board_size;
  const fighter = (side: "A" | "B") => {
    const { weapon, shield } = start.loadouts[side];
    return loadGladiator(side === "A" ? "Red" : "Blue", title(weapon), title(shield ?? ""));
  };
  const [A, B] = await Promise.all([fighter("A"), fighter("B"), image.decode()]);
  const sprites = { A, B };
  const board = context(document.createElement("canvas"));
  board.drawImage(image, 0, 0);
  board.strokeStyle = "rgba(94,51,24,0.32)";
  board.beginPath();
  for (let i = 0; i <= size; i++) {
    const t = i / size;
    board.moveTo(...project(t, 0));
    board.lineTo(...project(t, 1));
    board.moveTo(...project(0, t));
    board.lineTo(...project(1, t));
  }
  board.stroke();
  const ctx = context(canvas);
  return (scene: Scene) => {
    ctx.drawImage(board.canvas, 0, 0);
    const fighters = [...scene.state.gladiators].sort((a, b) => a.pos[1] - b.pos[1]);
    for (const { side, pos, hp } of fighters) {
      const [x, y] = project((pos[0] + 0.5) / size, (pos[1] + 0.72) / size).map(
        Math.round,
      ) as Point;
      const sprite = sprites[side];
      const pose = clip(sprite.layout, hp === 0 ? "knockout" : "idle");
      ctx.fillStyle = "#401b0e55";
      ctx.fillRect(x - 12, y - 1, 24, 3);
      drawGladiator(ctx, sprite, scene.facing[side], pose.row, pose.start, x, y);
    }
  };
}
