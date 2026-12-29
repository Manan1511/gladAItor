import type { Scene } from "../replay/timeline";
import type { Fighter } from "../replay/types";
import type { Side } from "../../api/types";
import type { Pose } from "./motion";
import { burst } from "./environment";
import { gold, ivory, ink, panel, text, blue, type Pen } from "./pixels";

export function shake(scene: Scene, next: Scene | undefined, ms: number) {
  if (!next || ms < 300 || ms >= 410) return 0;
  const heavy = next.cues.some(
    (c) =>
      c.effect === "hit" &&
      (Number(c.event.damage) > 20 ||
        scene.state.gladiators.some((f) => f.side === c.event.side && f.loadout.weapon === "axe")),
  );
  return heavy ? Math.round((Math.sin((ms - 300) / 12) * (410 - ms)) / 28) : 0;
}

export function aura(ctx: Pen, f: Fighter, turn: number, x: number, y: number) {
  if (f.helmet_until > turn) {
    ctx.fillStyle = "#86dfff26";
    ctx.beginPath();
    ctx.arc(x, y - 18, 23, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#aaebff";
    for (let i = 0; i < 40; i++)
      ctx.fillRect(
        x + Math.round(23 * Math.cos((i * Math.PI) / 20)),
        y - 18 + Math.round(23 * Math.sin((i * Math.PI) / 20)),
        2,
        2,
      );
  }
  if (f.laurel_until > turn) {
    ctx.fillStyle = "#e8fa69";
    for (let i = 0; i < 22; i++)
      ctx.fillRect(
        x + Math.round(17 * Math.cos((i * Math.PI) / 11)),
        y + Math.round(5 * Math.sin((i * Math.PI) / 11)),
        3,
        2,
      );
  }
}

export function weaponTrail(ctx: Pen, pose: Pose, f: Fighter, x: number, y: number, reach: number) {
  if (!["attack", "lunge"].includes(pose.animation) || pose.frame < 5 || pose.frame > 8) return;
  const [dx, dy] = { left: [-1, 0], right: [1, 0], down: [0, 1], up: [0, -1] }[pose.facing] as [
    number,
    number,
  ];
  const spear = f.loadout.weapon === "spear";
  ctx.fillStyle = ivory;
  if (spear) {
    const length = Math.round(reach * (pose.frame === 5 ? 0.72 : 1));
    for (let i = 10; i <= length; i += 3)
      ctx.fillRect(x + dx * i, y - 15 + dy * i, dx ? 3 : 1, dy ? 3 : 1);
  } else if (pose.animation === "attack") {
    const radius = f.loadout.weapon === "axe" ? 30 : 21;
    const angle = (pose.frame - 7) * 0.53;
    for (let i = 0; i < 17; i++) {
      const t = angle - i * 0.055;
      ctx.fillRect(
        x + Math.round(radius * (dx * Math.cos(t) - dy * Math.sin(t))),
        y - 17 + Math.round(radius * (dy * Math.cos(t) + dx * Math.sin(t))),
        2,
        2,
      );
    }
  }
}

export function flashes(next: Scene, side: Side, ms: number) {
  return (
    ms >= 465 && ms < 515 && next.cues.some((c) => c.effect === "scorch" && c.event.side === side)
  );
}

function floating(ctx: Pen, label: string, x: number, y: number, color: string) {
  const w = label.length * 6 + 6;
  ctx.fillStyle = ink;
  ctx.fillRect(x - w / 2, y - 2, w, 11);
  text(ctx, label, x, y, color, 1, true);
}

export function status(ctx: Pen, scene: Scene, side: Side, x: number, y: number) {
  const code = scene.notes?.[side]?.status;
  const warning = scene.cues.some((c) => c.effect === "warning" && c.event.side === side);
  if (!warning && (!code || code === "ok")) return;
  const label = code && code !== "ok" ? code : "?";
  const w = label.length * 6 + 10;
  panel(ctx, x - w / 2, y - 54, w, 15, "#ff7840");
  text(ctx, label, x, y - 50, gold, 1, true);
}

export function effects(
  ctx: Pen,
  pose: Pose,
  scene: Scene,
  next: Scene,
  ms: number,
  x: number,
  y: number,
  seed: number,
) {
  const index = pose.side === "A" ? 0 : 1;
  const prev = scene.state.gladiators[index],
    f = next.state.gladiators[index];
  const color = "#f3c681";
  if (pose.animation === "walk" || pose.animation === "lunge")
    burst(ctx, x, y, (ms % 200) / 200, color, seed, 4);
  if (pose.animation === "knockback") burst(ctx, x, y, (ms - 330) / 240, color, seed, 10);
  if (pose.impact?.kind === "brace") {
    const radius = pose.impact.progress * 29;
    ctx.fillStyle = gold;
    for (let i = 0; i < 28; i++)
      ctx.fillRect(
        x + Math.round(radius * Math.cos((i * Math.PI) / 14)),
        y + Math.round(0.45 * radius * Math.sin((i * Math.PI) / 14)),
        3,
        2,
      );
  }
  let absorbed = 0,
    fire = 0,
    damage = 0,
    bread = false;
  let hit = 300;
  for (const c of next.cues) {
    if (!("event" in c)) continue;
    const e = c.event;
    if (
      (c.effect === "hit" || c.effect === "braceHit" || c.effect === "counter") &&
      e.side &&
      e.side !== pose.side
    ) {
      damage += Number(e.damage) || 0;
      hit = c.effect === "braceHit" ? 210 : c.effect === "counter" ? 432 : 300;
    }
    if (e.side !== pose.side) continue;
    if (c.effect === "pickup") {
      bread ||= e.gift === "bread";
      burst(ctx, x, y - 16, (ms - 405) / 190, "#faff86", seed, 16);
    }
    if (c.effect === "knockout") burst(ctx, x, y - 6, (ms - 450) / 150, "#ffe7bd", seed + 3, 15);
    if (c.effect === "absorb") absorbed += Number(e.absorbed) || 0;
    if (c.effect === "scorch") fire += Number(e.damage) || 0;
    if (c.effect === "warning" && ms < 330)
      floating(ctx, "?", x, y - 40 - Math.floor(ms / 25), gold);
  }
  // Combat damage is before absorption. Fire events already report HP removed.
  const lost = Math.max(0, Math.min(prev.hp, damage - absorbed));
  const healed = bread ? Math.max(0, f.hp - prev.hp + lost + fire) : 0;
  if (absorbed && ms >= (damage ? hit : 465)) {
    burst(ctx, x, y - 23, (ms - (damage ? hit : 465)) / 160, gold, seed + 1);
    floating(ctx, "-" + String(absorbed), x + 18, y - 32, blue);
  }
  const offset = Math.floor(Math.max(0, ms - hit) / 17);
  if (lost && ms >= hit) floating(ctx, "-" + String(lost), x, y - 41 - offset, "#ff8166");
  if (healed && ms >= 405) floating(ctx, "+" + String(healed), x - 12, y - 29 - offset, "#98ff84");
  if (fire && ms >= 465)
    floating(ctx, "-" + String(fire), x + 10, y - 38 - Math.floor((ms - 465) / 11), "#ffa14e");
}
