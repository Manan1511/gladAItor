import { planMotion, restingPose, sampleMotion, type Pose } from "./motion";
import { clip, drawGladiator, loadGladiator } from "../sprites";
import type { Scene } from "../replay/timeline";
import type { Validated } from "../replay/types";
import type { Names } from "./announcer";
import { crowdLayer, drawGifts, fireLayer, loadLayer } from "./environment";
import { confetti, drawHud, resultPanel } from "./hud";
import { aura, effects, flashes, shake, status, weaponTrail } from "./effects";
import { BEAT_MS } from "../player/playback";

import { project, width, height, type Point } from "./projection";
export { project } from "./projection";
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
async function loadArt(start: Validated) {
  const image = new Image();
  image.src = "/atlas/arena.png";
  const fighter = (side: "A" | "B") => {
    const { weapon, shield } = start.loadouts[side];
    return loadGladiator(side === "A" ? "Red" : "Blue", title(weapon), title(shield ?? ""));
  };
  const [A, B, flame, gifts] = await Promise.all([
    fighter("A"),
    fighter("B"),
    loadLayer("fire"),
    loadLayer("gifts"),
    image.decode(),
  ]);
  return { image, A, B, flame, gifts };
}

// Keep the art for as long as the hall keeps this replay, including across a
// restart. A failed download must be retried while the stage still wants it.
const prepared = new WeakMap<Validated, ReturnType<typeof loadArt>>();
export function prepareArena(start: Validated) {
  let art = prepared.get(start);
  if (!art) {
    art = loadArt(start).catch((error: unknown) => {
      prepared.delete(start);
      throw error;
    });
    prepared.set(start, art);
  }
  return art;
}

export async function createArena(
  canvas: HTMLCanvasElement,
  start: Validated,
  names: Names,
  mode: "full" | "tv" | "thumbnail",
) {
  const { image, A, B, flame, gifts } = await prepareArena(start);
  const size = start.rules.board_size;
  const drawFire = fireLayer(start, flame);
  const crowd = crowdLayer(start.seed);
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
  const hud = context(document.createElement("canvas"));
  let lastHud: Scene | undefined;
  const mask = context(document.createElement("canvas"));
  function draw(
    pose: Pose,
    scene: Scene,
    next: Scene | undefined,
    elapsed: number,
    reduced: boolean,
  ) {
    const [x, y] = feet(pose.pos).map(Math.round) as Point;
    const sprite = sprites[pose.side];
    const clipInfo = clip(sprite.layout, pose.animation);
    const f = scene.state.gladiators[pose.side === "A" ? 0 : 1];
    ctx.fillStyle = "#401b0e55";
    ctx.fillRect(x - 12, y - 1, 24, 3);
    aura(ctx, f, scene.state.turn, x, y);
    if (pose.trail) {
      ctx.globalAlpha = 0.28;
      drawGladiator(ctx, sprite, pose.facing, clipInfo.row, pose.frame, ...feet(pose.trail));
      ctx.globalAlpha = 1;
    }
    const flash =
      !reduced &&
      ((pose.impact && pose.impact.progress < 0.36) || (next && flashes(next, pose.side, elapsed)));
    if (flash) mask.clearRect(0, 0, width, height);
    drawGladiator(
      flash ? mask : ctx,
      sprite,
      pose.facing,
      clipInfo.row,
      clipInfo.start + pose.frame,
      x,
      y,
    );
    if (flash) {
      mask.globalCompositeOperation = "source-atop";
      mask.fillStyle = pose.impact?.kind === "block" ? "#bceaff99" : "#fffbe4aa";
      mask.fillRect(0, 0, width, height);
      mask.globalCompositeOperation = "source-over";
      ctx.drawImage(mask.canvas, 0, 0);
    }
    if (!reduced) {
      const vertical = pose.facing === "up" || pose.facing === "down";
      const reach = Math.min(65, ((vertical ? 195 : 400) * Number(start.rules.spear_reach)) / size);
      weaponTrail(ctx, pose, f, x, y, reach);
    }
  }

  let target: Scene | undefined;
  let motions: ReturnType<typeof planMotion> | undefined;
  return (scene: Scene, next: Scene | undefined, elapsed: number, reduced: boolean) => {
    if (target !== next) {
      target = next;
      motions = next ? planMotion(scene, next) : undefined;
    }
    const sample = motions && elapsed > 0 ? motions : undefined;
    const a = sample
      ? sampleMotion(sample.A, scene.state.turn, elapsed, reduced)
      : restingPose(scene, 0, reduced);
    const b = sample
      ? sampleMotion(sample.B, scene.state.turn, elapsed, reduced)
      : restingPose(scene, 1, reduced);
    const offset = reduced ? 0 : shake(scene, next, elapsed);
    ctx.save();
    if (offset) {
      ctx.fillStyle = "#31191a";
      ctx.fillRect(0, 0, width, height);
      ctx.translate(offset, Math.round(-offset / 2));
    }
    ctx.drawImage(board.canvas, 0, 0);
    crowd(ctx, scene, next, elapsed, reduced);
    const spread = next && next.rings !== scene.rings && elapsed >= 465;
    drawFire(ctx, spread ? next : scene, spread ? elapsed - BEAT_MS : elapsed, reduced);
    drawGifts(ctx, gifts, start, scene, next, elapsed, reduced);
    const actors = a.pos[1] <= b.pos[1] ? [a, b] : [b, a];
    for (const pose of actors) draw(pose, scene, next, elapsed, reduced);
    for (const pose of actors) {
      const [x, y] = feet(pose.pos).map(Math.round) as Point;
      if (pose.impact) drawImpact(ctx, pose.impact, x, y);
      if (next && elapsed && !reduced)
        effects(ctx, pose, scene, next, elapsed, x, y, start.seed + scene.state.turn);
      status(ctx, scene, pose.side, x, y);
    }
    ctx.restore();
    if (
      mode === "full" &&
      !reduced &&
      next &&
      elapsed > 465 &&
      "result" in start &&
      start.result.winner &&
      next.state.turn === start.result.turn
    )
      confetti(ctx, start.seed, (elapsed - 465) / (BEAT_MS - 465));
    if (lastHud !== scene) {
      hud.clearRect(0, 0, width, height);
      drawHud(hud, scene, names, start, gifts, mode === "thumbnail");
      lastHud = scene;
    }
    ctx.drawImage(hud.canvas, 0, 0);
    // The TV page owns its result scene. Never infer or display a streamed winner.
    if (mode === "full" && "result" in start && scene.state.turn === start.result.turn)
      resultPanel(ctx, start.result, names, start.seed, reduced);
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
