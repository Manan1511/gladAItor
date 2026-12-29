import type { MatchResult, Side } from "../../api/types";
import type { Scene } from "../replay/timeline";
import type { ReplayEvent, Snapshot } from "../replay/types";
import { shorten } from "./pixels";

export type Names = Record<Side, string>;

export const reasons: Record<MatchResult["reason"], string> = {
  knockout: "Knockout",
  double_knockout: "Double knockout",
  timeout_hp: "Time limit - HP",
  tiebreak_damage: "Damage tiebreak",
  tie: "Tie",
  forfeit: "Forfeit",
  double_forfeit: "Double forfeit",
};

export function resultTitle(result: MatchResult, names: Names) {
  return result.winner === null ? "Draw" : names[result.winner] + " wins!";
}

export function giftCountdown({ incoming_gift: gift, turn, outcome }: Snapshot) {
  if (!gift || outcome || gift.lands_on <= turn) return null;
  const left = gift.lands_on - turn;
  return gift.kind + " lands in " + String(left) + (left === 1 ? " turn" : " turns");
}

type Line = (actor: string, e: ReplayEvent) => string;
const messages: Record<ReplayEvent["kind"], [number, Line]> = {
  knocked_out: [10, (n) => n + " is knocked out!"],
  riposte: [9, (n) => n + " counters with a parma riposte!"],
  braced_hit: [9, (n) => n + " stops the charge with a brace!"],
  pushed: [8, (n) => n + " is pushed back by a spear!"],
  push_blocked: [8, (n) => n + " holds ground. Push blocked!"],
  blocked: [8, (n) => n + " blocks with a shield!"],
  helmet_absorbed: [8, (n, e) => n + " - helmet absorbs " + String(e.absorbed)],
  gift_picked: [8, (n, e) => n + " picks up " + String(e.gift) + "!"],
  fire_spread: [8, (_, e) => "Fire spreads to ring " + String(e.rings) + "!"],
  attack_hit: [
    7,
    (n, e) =>
      n + (e.strike === "lunge" ? " lunges for " : " lands a hit for ") + String(e.damage) + "!",
  ],
  gift_landed: [6, (_, e) => "A gift lands on the sand - " + String(e.gift) + "!"],
  gift_announced: [6, (_, e) => "The crowd throws a gift - " + String(e.gift) + "!"],
  gift_burned: [6, (_, e) => "Fire consumes the " + String(e.gift) + "!"],
  illegal_action: [5, (n, e) => n + " cannot act - " + String(e.reason).replaceAll("_", " ")],
  effect_expired: [4, (n, e) => n + " loses the " + String(e.effect)],
  fire_damage: [3, (n, e) => n + " takes " + String(e.damage) + " fire damage"],
  attack_missed: [
    2,
    (n, e) => n + (e.strike === "lunge" ? " lunges and misses" : " swings and misses"),
  ],
  move_blocked: [2, (n) => n + " is blocked!"],
  lunged: [1, (n) => n + " lunges forward"],
  moved: [0, (n) => n + " moves across the sand"],
  match_over: [-1, () => "The bout is over"],
};

/** Text alternative for screen readers. Only the gift countdown appears on the canvas. */
export function announce(scene: Scene, names: Names) {
  if (!scene.state.turn) return "The gladiators enter the arena";
  let priority = -2,
    line = "The fighters hold position";
  for (const cue of scene.cues) {
    if (!("event" in cue)) {
      if (priority < 1) {
        priority = 1;
        line =
          shorten(names[cue.side], 14) +
          (cue.effect === "brace" ? " braces the spear" : " raises a shield");
      }
      continue;
    }
    const e = cue.event;
    const [score, say] = messages[e.kind];
    if (score > priority) {
      priority = score;
      line = say(e.side ? shorten(names[e.side], 14) : "", e);
    }
  }
  return priority < 4 ? (giftCountdown(scene.state) ?? line) : line;
}
