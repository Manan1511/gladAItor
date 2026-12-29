import { planMotion, restingPose, sampleMotion, type Pose } from "./motion";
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
export async function createArena(canvas: HTMLCanvasElement, start: Start, reduced = false) {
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
  const feet = ([x, y]: Point) => project((x + 0.5) / size, (y + 0.72) / size);
  function draw(pose: Pose) {
    const [x, y] = feet(pose.pos).map(Math.round) as Point;
    const sprite = sprites[pose.side];
    const clipInfo = clip(sprite.layout, pose.animation);
    ctx.fillStyle = "#401b0e55";
    ctx.fillRect(x - 12, y - 1, 24, 3);
    if (pose.trail) {
      ctx.globalAlpha = 0.28;
      drawGladiator(ctx, sprite, pose.facing, clipInfo.row, pose.frame, ...feet(pose.trail));
      ctx.globalAlpha = 1;
    }
    drawGladiator(ctx, sprite, pose.facing, clipInfo.row, clipInfo.start + pose.frame, x, y);
  }

  let target: Scene | undefined;
  let motions: ReturnType<typeof planMotion> | undefined;
  return (scene: Scene, next?: Scene, elapsed = 0) => {
    if (target !== next) {
      target = next;
      motions = next ? planMotion(scene, next) : undefined;
    }
    const a =
      motions && elapsed > 0
        ? sampleMotion(motions.A, scene.state.turn, elapsed, reduced)
        : restingPose(scene, 0, reduced);
    const b =
      motions && elapsed > 0
        ? sampleMotion(motions.B, scene.state.turn, elapsed, reduced)
        : restingPose(scene, 1, reduced);
    ctx.drawImage(board.canvas, 0, 0);
    // Depth changes while crossing rows, not only at turn boundaries.
    if (a.pos[1] <= b.pos[1]) {
      draw(a);
      draw(b);
    } else {
      draw(b);
      draw(a);
    }
    for (const pose of [a, b]) {
      if (pose.impact) drawImpact(ctx, pose.impact, ...feet(pose.pos));
    }
  };
}

/** Small contact marks remain visible even when a shield overlaps the attacker. */
function drawImpact(
  ctx: CanvasRenderingContext2D,
  impact: NonNullable<Pose["impact"]>,
  x: number,
  y: number,
) {
  const { progress, kind } = impact;
  const radius = Math.round(4 + progress * 14);
  const size = progress < 0.55 ? 3 : 2;
  const cx = Math.round(x),
    cy = Math.round(y) - 18;
  ctx.fillStyle =
    kind === "block"
      ? "#bceaff"
      : kind === "fire"
        ? "#ff872e"
        : kind === "riposte"
          ? "#ffdc4c"
          : "#fff1a6";
  for (const dx of [-1, 1])
    for (const dy of [-1, 1]) {
      ctx.fillRect(cx + dx * radius, cy + dy * radius, size, size);
      if (progress < 0.6) ctx.fillRect(cx + dx * (radius - 2), cy + dy * (radius - 2), 2, 2);
    }
}
