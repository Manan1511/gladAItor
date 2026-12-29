import type { MatchResult, Side } from "../../api/types";
import type { Fighter, Start } from "../replay/types";
import type { Scene } from "../replay/timeline";
import { giftCountdown, reasons, resultTitle, type Names } from "./announcer";
import { type Layer, fireWarning } from "./environment";
import { panel, text, shorten, ivory, gold, red, blue, ink, noise, type Pen } from "./pixels";

export function readiness(fighter: Fighter, turn: number) {
  const axe = fighter.loadout.weapon === "axe";
  const label = axe ? "AXE" : fighter.loadout.weapon === "spear" ? "BRACE" : "LUNGE";
  // A snapshot is after turn N. The next opportunity to act is N + 1.
  const remaining = Math.max(
    0,
    (axe ? fighter.attack_ready_turn : fighter.special_ready_turn) - turn - 1,
  );
  return label + " " + (remaining ? String(remaining) + "T" : "READY");
}

function badge(ctx: Pen, x: number, y: number, side: Side) {
  const a = side === "A";
  ctx.fillStyle = a ? "#b32e29" : "#2858a7";
  ctx.fillRect(x, y, 15, 12);
  ctx.fillRect(x + (a ? 2 : 0), y + 12, a ? 11 : 15, 2);
  if (a) {
    ctx.fillRect(x + 4, y + 14, 7, 2);
    ctx.fillRect(x + 6, y + 16, 3, 1);
  } else {
    ctx.fillRect(x, y + 14, 5, 2);
    ctx.fillRect(x + 10, y + 14, 5, 2);
  }
  text(ctx, side, x + 5, y + 3);
}

function gear(ctx: Pen, f: Fighter, x: number, y: number) {
  const { weapon, shield } = f.loadout;
  ctx.fillStyle = "#b5783c";
  ctx.fillRect(x + 3, y + 3, 2, 9);
  ctx.fillStyle = ivory;
  if (weapon === "axe") {
    ctx.fillRect(x, y, 8, 5);
    ctx.fillRect(x, y - 1, 2, 7);
    ctx.fillRect(x + 6, y - 1, 2, 7);
  } else {
    ctx.fillRect(x + 3, y - 1, 2, weapon === "gladius" ? 8 : 4);
    ctx.fillRect(x + 2, y + 1, 4, 3);
    if (weapon === "gladius") {
      ctx.fillStyle = gold;
      ctx.fillRect(x, y + 6, 8, 2);
    }
  }
  if (shield) {
    const round = shield === "parma";
    ctx.fillStyle = gold;
    ctx.fillRect(x + 11, y + 1, 9, round ? 8 : 11);
    if (round) {
      ctx.fillRect(x + 10, y + 2, 11, 6);
      ctx.fillRect(x + 13, y, 5, 10);
    }
    ctx.fillStyle = f.side === "A" ? red : blue;
    ctx.fillRect(x + 12, y + 2, 7, round ? 6 : 9);
    ctx.fillStyle = ink;
    ctx.fillRect(x + 14, y + 4, 3, 3);
  }
}

function fighterPanel(
  ctx: Pen,
  f: Fighter,
  turn: number,
  name: string,
  gift: Layer,
  limit: number,
) {
  const a = f.side === "A",
    x = a ? 7 : 425,
    tint = a ? red : blue;
  panel(ctx, x, 6, 192, 61);
  badge(ctx, x + 8, 12, f.side);
  text(ctx, shorten(name === f.side ? "Team " + name : name, 11), x + 29, 12, ivory, 2);
  gear(ctx, f, x + 161, 14);
  ctx.fillStyle = ink;
  ctx.fillRect(x + 8, 30, 176, 12);
  const health = f.hp ? Math.max(1, Math.round((174 * f.hp) / f.max_hp)) : 0;
  ctx.fillStyle = a ? "#ce352c" : "#306bd5";
  ctx.fillRect(x + 9, 31, health, 10);
  ctx.fillStyle = tint;
  ctx.fillRect(x + 9, 31, health, 3);
  ctx.fillStyle = "#31171b90";
  for (let k = 1; k < 10; k++) ctx.fillRect(x + 8 + Math.round(17.5 * k), 31, 1, 10);
  text(ctx, `HP ${f.hp}/${f.max_hp}`, x + 9, 45, ivory);
  text(ctx, readiness(f, turn), x + 113, 45, gold);
  const { weapon, shield } = f.loadout;
  text(ctx, weapon + (shield ? " + " + shield : ""), x + 9, 55, tint);
  if (shield) {
    text(ctx, "GUARD", x + 113, 55, gold);
    for (let i = 0; i < Math.min(limit, 6); i++) {
      ctx.fillStyle = i < f.guard_streak ? gold : "#806144";
      ctx.fillRect(x + 146 + 6 * i, 55, 4, 7);
    }
  }
  const armor = f.helmet_until - turn,
    laurel = f.laurel_until - turn;
  if (armor > 0 || laurel > 0) {
    const left = a ? x : x + 56;
    panel(ctx, left, 69, 136, 19);
    if (armor > 0) {
      gift(ctx, "helmet", left + 12, 85);
      text(ctx, `${f.helmet_absorb} / ${armor}T`, left + 22, 75, blue);
    }
    if (laurel > 0) {
      gift(ctx, "laurel", left + 92, 85);
      text(ctx, String(laurel) + "T", left + 104, 75, "#c0ee85");
    }
  }
}

export function drawHud(
  ctx: Pen,
  scene: Scene,
  names: Names,
  start: Start,
  gifts: Layer,
  compact: boolean,
) {
  const { turn, gladiators } = scene.state;
  const { rules } = start;
  for (const f of gladiators)
    fighterPanel(ctx, f, turn, names[f.side], gifts, Number(rules.guard_streak_limit));
  panel(ctx, 251, 6, 122, 37);
  text(ctx, "TURN", 312, 12, gold, 1, true);
  const count = String(turn) + "/" + String(rules.max_turns);
  text(ctx, count, 312, 23, ivory, count.length <= 9 ? 2 : 1, true);
  if (fireWarning(rules, turn, scene.rings)) {
    const left =
      Number(rules.fire_start_turn) + scene.rings * Number(rules.fire_ring_interval) - turn;
    panel(ctx, 262, 45, 100, 16, "#e05e26");
    text(ctx, "FIRE IN " + String(left), 312, 50, "#ff9854", 1, true);
  }
  const line = compact ? null : giftCountdown(scene.state);
  if (line) {
    const w = Math.max(312, line.length * 12 + 30);
    panel(ctx, 312 - w / 2, 319, w, 26);
    text(ctx, line, 312, 325, ivory, 2, true);
  }
}

export function confetti(ctx: Pen, seed: number, t: number) {
  for (let i = 0; i < 86; i++) {
    const x = Math.floor(noise(seed, i) * 624);
    const y = Math.floor(((noise(seed, i + 200) + t * 0.52) % 1) * 335);
    ctx.fillStyle = [red, blue, gold, ivory][i % 4] ?? gold;
    ctx.fillRect(x, y, 2 + (i % 3), 3);
  }
}

export function resultPanel(
  ctx: Pen,
  result: MatchResult,
  names: Names,
  seed: number,
  reduced: boolean,
) {
  ctx.fillStyle = "#170e1866";
  ctx.fillRect(0, 0, 624, 351);
  if (result.winner && !reduced) confetti(ctx, seed, 1);
  panel(ctx, 130, 113, 364, 123, gold);
  text(ctx, "FINAL RESULT", 312, 126, gold, 1, true);
  const name = result.winner ? shorten(names[result.winner], 20) : "";
  const title = result.winner ? name + " WINS!" : resultTitle(result, names);
  text(ctx, title, 312, 144, ivory, title.length <= 18 ? 3 : 2, true);
  text(ctx, reasons[result.reason], 312, 175, gold, 2, true);
  text(ctx, `A ${result.hp[0]} HP`, 226, 199, red, 2, true);
  text(ctx, `B ${result.hp[1]} HP`, 398, 199, blue, 2, true);
  text(ctx, String(result.turn) + " TURNS", 312, 220, ivory, 1, true);
}
