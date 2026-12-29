import type { Loadout, MatchResult, Side } from "../../api/types";

export type Position = [number, number];
type Action =
  { type: "move"; dir: "N" | "S" | "E" | "W" } | { type: "attack" | "guard" | "special" | "wait" };
type Gift = { kind: "bread" | "helmet" | "laurel"; pos: Position };
export interface Fighter {
  side: Side;
  loadout: Loadout;
  pos: Position;
  hp: number;
  max_hp: number;
  guard_streak: number;
  special_ready_turn: number;
  attack_ready_turn: number;
  helmet_absorb: number;
  helmet_until: number;
  laurel_until: number;
  damage_dealt: number;
  last_action: Action | null;
}
export interface Snapshot {
  turn: number;
  seed: number;
  gladiators: [Fighter, Fighter];
  rng: { state: string; inc: string };
  floor_gift: Gift | null;
  incoming_gift: (Gift & { lands_on: number }) | null;
  outcome: MatchResult | null;
}
export const effects = {
  illegal_action: "warning",
  moved: "walk",
  move_blocked: "stumble",
  lunged: "lunge",
  attack_hit: "hit",
  attack_missed: "miss",
  blocked: "block",
  riposte: "counter",
  helmet_absorbed: "absorb",
  braced_hit: "braceHit",
  pushed: "knockback",
  push_blocked: "impact",
  gift_announced: "announce",
  gift_landed: "drop",
  gift_picked: "pickup",
  gift_burned: "burn",
  effect_expired: "expire",
  fire_spread: "ignite",
  fire_damage: "scorch",
  knocked_out: "knockout",
  match_over: "finish",
} as const;
export interface ReplayEvent {
  kind: keyof typeof effects;
  turn: number;
  side?: Side;
  [key: string]: unknown;
}
export interface Turn {
  turn: number;
  moves: Record<Side, Action>;
  state: Snapshot;
  events: ReplayEvent[];
  notes?: Partial<
    Record<Side, { status: "ok" | "timeout" | "crash" | "invalid"; raw?: string; error?: string }>
  >;
}
export interface Start {
  schema_version: 1;
  engine_version: string;
  rules_hash: string;
  seed: number;
  rules: { board_size: number; max_turns: number; [key: string]: unknown };
  loadouts: Record<Side, Loadout>;
  initial_state: Snapshot;
}
export interface Complete extends Start {
  turns: Turn[];
  meta: Record<string, unknown>;
  result: MatchResult;
  forfeit?: { sides: Side[]; after_turn: number; reason: string };
}
export type Validated = Complete | (Start & { total: number; turns: Turn[] });
