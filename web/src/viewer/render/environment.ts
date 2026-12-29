import type { Scene } from "../replay/timeline";
import type { Start } from "../replay/types";
import { BEAT_MS } from "../player/playback";
import { gold, ink, noise, panel, text, type Pen } from "./pixels";
import { project, type Point, width } from "./projection";

interface Atlas {
  anchor: Point;
  frames: Record<string, [number, number, number, number]>;
}
export async function loadLayer(name: "gifts" | "fire") {
  const image = new Image();
  image.src = "/atlas/" + name + ".png";
  const [response] = await Promise.all([fetch("/atlas/" + name + ".json"), image.decode()]);
  if (!response.ok) throw new Error("Missing " + name + " sprite atlas");
  const { anchor, frames } = (await response.json()) as Atlas;
  return (ctx: Pen, frame: string, x: number, y: number, scale = 1) => {
    const rect = frames[frame];
    if (!rect) return;
    ctx.drawImage(
      image,
      ...rect,
      Math.round(x - anchor[0] * scale),
      Math.round(y - anchor[1] * scale),
      Math.round(rect[2] * scale),
      Math.round(rect[3] * scale),
    );
  };
}
export type Layer = Awaited<ReturnType<typeof loadLayer>>;

export function ringOf(x: number, y: number, size: number) {
  return Math.min(x, y, size - 1 - x, size - 1 - y);
}
export function fireWarning(rules: Start["rules"], turn: number, rings: number) {
  const start = Number(rules.fire_start_turn),
    interval = Number(rules.fire_ring_interval);
  const left = start + interval * rings - turn;
  return rings < Math.floor(rules.board_size / 2) && left > 0 && left <= 3;
}

function quad(x: number, y: number, size: number) {
  const shape = new Path2D();
  shape.moveTo(...project(x / size, y / size));
  shape.lineTo(...project((x + 1) / size, y / size));
  shape.lineTo(...project((x + 1) / size, (y + 1) / size));
  shape.lineTo(...project(x / size, (y + 1) / size));
  shape.closePath();
  return shape;
}

export function fireLayer(start: Start, flame: Layer) {
  const { rules, seed } = start,
    size = rules.board_size;
  const tiles: { shape: Path2D; u: number; v: number; ring: number; phase: number }[] = [];
  for (let y = 0; y < size; y++)
    for (let x = 0; x < size; x++) {
      const ring = ringOf(x, y, size);
      if (ring === Math.floor(size / 2)) continue;
      const [u, v] = project((x + 0.5) / size, (y + 0.87) / size);
      tiles.push({
        shape: quad(x, y, size),
        u,
        v,
        ring,
        phase: Math.floor(noise(seed, y * size + x) * 40),
      });
    }
  const scale = Math.min(1, 13 / size);
  return (ctx: Pen, scene: Scene, ms: number, reduced: boolean) => {
    const warning = fireWarning(rules, scene.state.turn, scene.rings);
    if (!warning && !scene.rings) return;
    const time = reduced ? 0 : scene.state.turn * BEAT_MS + ms;
    const blink = Math.floor(time / 150) % 2;
    ctx.fillStyle = "#591c11ae";
    for (const tile of tiles) if (tile.ring < scene.rings) ctx.fill(tile.shape);
    ctx.fillStyle = blink ? "#ff7a2688" : "#f853183d";
    ctx.strokeStyle = "#cc4819";
    for (const { ring, shape, u, v, phase } of tiles) {
      if (ring < scene.rings) {
        flame(ctx, "flame/" + String((Math.floor(time / 120) + phase) % 4), u, v, scale);
        if (!reduced && phase % 3 === 0) {
          const rise = (Math.floor(time / 26) + phase) % 23;
          ctx.fillStyle = rise > 15 ? "#ff8d28" : "#fff394";
          ctx.fillRect(
            Math.round(u + Math.sin(phase + rise / 6) * 5),
            Math.round(v - (10 + rise) * scale),
            2,
            2,
          );
          ctx.fillStyle = blink ? "#ff7a2688" : "#f853183d";
        }
      } else if (warning && ring === scene.rings) {
        ctx.fill(shape);
        ctx.stroke(shape);
      }
    }
  };
}

export function burst(
  ctx: Pen,
  x: number,
  y: number,
  progress: number,
  color: string,
  seed: number,
  count = 9,
) {
  if (progress < 0 || progress >= 1) return;
  ctx.fillStyle = color;
  for (let i = 0; i < count; i++) {
    const dx = (noise(seed, i) - 0.5) * 36 * progress;
    const dy = -noise(seed, 30 + i) * 26 * progress + 16 * progress * progress;
    ctx.fillRect(Math.round(x + dx), Math.round(y + dy), progress < 0.65 ? 3 : 2, 2);
  }
}

export function drawGifts(
  ctx: Pen,
  gift: Layer,
  start: Start,
  scene: Scene,
  next: Scene | undefined,
  ms: number,
  reduced: boolean,
) {
  const size = start.rules.board_size;
  const feet = ([x, y]: Point) => project((x + 0.5) / size, (y + 0.72) / size);
  const { floor_gift: floor, incoming_gift: incoming, turn } = scene.state;
  const landing = incoming?.lands_on === turn + 1;
  const active = ms > 0 && !reduced ? next : undefined;
  const landingIndex = active?.cues.findIndex((c) => c.effect === "drop") ?? -1;
  const picked = active?.cues.some((c, i) => c.effect === "pickup" && i > landingIndex);
  const burned = active?.cues.some((c) => c.effect === "burn");
  if (floor) {
    const [x, y] = feet(floor.pos);
    if (!(active && ((picked && ms > 400) || (burned && ms > 485) || (landing && ms > 405)))) {
      ctx.fillStyle = "#4e241c70";
      ctx.fillRect(Math.round(x) - 7, Math.round(y) - 2, 14, 3);
      gift(ctx, floor.kind, x, y);
    }
    if (burned) burst(ctx, x, y - 5, (ms - 470) / 130, "#ff8b36", turn);
  }
  if (incoming) {
    const [x, y] = feet(incoming.pos);
    const left = incoming.lands_on - turn;
    if (!landing || !active || ms < 405) {
      const shape = quad(...incoming.pos, size);
      ctx.fillStyle = "#fff08d55";
      ctx.fill(shape);
      ctx.save();
      ctx.strokeStyle = "#6b3418";
      ctx.setLineDash([3, 2]);
      ctx.stroke(shape);
      ctx.restore();
      const count = left <= Number(start.rules.gift_warning_turns) ? String(left) : "!";
      panel(ctx, Math.round(x) - 15, Math.round(y) - 23, 30, 17);
      gift(ctx, incoming.kind, x - 6, y - 9);
      text(ctx, count, x + 6, y - 18, gold, 1, true);
    }
    if (landing && active) {
      const t = Math.min(1, ms / 405);
      if (!picked || ms < 435) gift(ctx, incoming.kind, x, y - 85 * (1 - t * t));
      burst(ctx, x, y, (ms - 405) / 190, "#fff0b4", turn);
    }
  }
  if (active?.cues.some((c) => c.effect === "announce") && active.state.incoming_gift) {
    const { kind, pos } = active.state.incoming_gift;
    const [x, y] = feet(pos);
    const t = ms / BEAT_MS;
    const origin = x < width / 2 ? 79 : width - 79;
    gift(ctx, kind, origin + (x - origin) * t, 112 + (y - 134) * t - 75 * Math.sin(Math.PI * t));
  }
}

// Coordinates follow the two stone terraces, leaving the gates and banners clear.
export function crowdLayer(seed: number) {
  const people: { x: number; y: number; skin: string; cloth: string; phase: number }[] = [];
  for (const side of [0, 1])
    for (let tier = 0; tier < 3; tier++)
      for (let i = 0; i < 14; i++) {
        const n = people.length,
          t = i / 13;
        const u = Math.round(122 - 100 * t - 12 * tier);
        if (u < 5) continue;
        const y = Math.round(85 + 54 * t + 96 * t * t - 14 * tier);
        const skin = noise(seed, n) > 0.5 ? "#ffc284" : "#b97147";
        const cloth = noise(seed, 300 + n) < 0.3 ? "#f9d899" : side ? "#446bc4" : "#be4336";
        people.push({ x: side ? width - u : u, y, skin, cloth, phase: noise(seed, n + 40) });
      }
  return (ctx: Pen, scene: Scene, active: Scene | undefined, ms: number, reduced: boolean) => {
    const time = reduced ? 0 : scene.state.turn * BEAT_MS + ms;
    const cheer =
      !reduced &&
      ms > 280 &&
      active?.cues.some((c) => c.effect === "hit" || c.effect === "knockout");
    const big = cheer && active?.cues.some((c) => c.effect === "knockout");
    const throwing =
      ms > 50 && ms < 300 && !reduced && active?.cues.some((c) => c.effect === "announce");
    for (const p of people) {
      const arms = (cheer && (big || p.phase > 0.38)) || (throwing && Math.abs(p.y - 112) < 9);
      const y = p.y - Math.round(arms ? (big ? 5 : 3) : Math.floor(time / 420 + p.phase * 2) % 2);
      const x = p.x,
        face = x < width / 2 ? 1 : -1;
      // Dark hair, a face turned inwards, a tunic, then the near arm.
      ctx.fillStyle = ink;
      ctx.fillRect(x - 4, y + 1, 9, 5);
      ctx.fillRect(x - 3, y - 6, 7, 9);
      ctx.fillRect(x - 2, y - 7, 5, 1);
      ctx.fillStyle = p.cloth;
      ctx.fillRect(x - 3, y + 1, 7, 4);
      ctx.fillStyle = p.skin;
      ctx.fillRect(x - 2 + face, y - 4, 5, 4);
      ctx.fillRect(x - 1 + face, y, 3, 2);
      ctx.fillStyle = ink;
      ctx.fillRect(x + 2 * face, y - 3, 1, 1);
      ctx.fillStyle = p.phase > 0.72 ? gold : "#75452d";
      ctx.fillRect(x - 2, y - 6, 4, 1);
      ctx.fillStyle = p.skin;
      if (arms) {
        ctx.fillRect(x - 5, y - 4, 2, 7);
        ctx.fillRect(x + 4, y - 4, 2, 7);
      } else {
        ctx.fillRect(x - 3 * face, y + 2, 1, 2);
        ctx.fillRect(x - 2 * face, y + 3, 2, 1);
      }
    }
  };
}
