import type { Side } from "../../api/types";
import type { Facing } from "../sprites";
import {
  effects,
  type Position,
  type ReplayEvent,
  type Snapshot,
  type Start,
  type Turn,
} from "./types";
import { validate, validateBatch } from "./validate";

export type Cue =
  | { effect: (typeof effects)[keyof typeof effects]; event: ReplayEvent }
  | { effect: "guard" | "brace"; side: Side };

export interface Scene {
  state: Snapshot;
  facing: Record<Side, Facing>;
  rings: number;
  cues: Cue[];
  notes?: Turn["notes"];
}

export function toward([x, y]: Position, [a, b]: Position): Facing {
  if (Math.abs(a - x) > Math.abs(b - y)) return a > x ? "right" : "left";
  return b > y ? "down" : "up";
}
const sides = ["A", "B"] as const;

function checkState(start: Start, state: Snapshot, index: number) {
  if (state.turn !== index || state.seed !== start.seed)
    throw new Error("Invalid snapshot at turn " + String(index));
  for (const gift of [state.floor_gift, state.incoming_gift])
    if (gift?.pos.some((n) => n >= start.rules.board_size))
      throw new Error("Invalid gift position at turn " + String(index));
  for (const [i, g] of state.gladiators.entries()) {
    const loadout = start.loadouts[g.side];
    if (
      g.side !== sides[i] ||
      g.pos.some((n) => n >= start.rules.board_size) ||
      g.hp > g.max_hp ||
      g.loadout.weapon !== loadout.weapon ||
      g.loadout.shield !== loadout.shield
    )
      throw new Error("Invalid gladiator at turn " + String(index));
  }
}

function advance(start: Start, previous: Scene, turn: Turn): Scene {
  const index = previous.state.turn + 1;
  if (turn.turn !== index) throw new Error("Expected turn " + String(index));
  checkState(start, turn.state, index);
  const facing = { ...previous.facing };
  let rings = previous.rings;
  const cues: Cue[] = [];
  for (const side of sides) {
    if (turn.events.some((e) => e.kind === "illegal_action" && e.side === side)) continue;
    const action = turn.moves[side];
    if (action.type === "guard") cues.push({ effect: "guard", side });
    if (action.type === "special" && start.loadouts[side].weapon === "spear")
      cues.push({ effect: "brace", side });
    if (action.type === "move")
      facing[side] = ({ N: "up", S: "down", E: "right", W: "left" } as const)[action.dir];
    if (action.type === "attack" || action.type === "special" || action.type === "guard") {
      const [a, b] = previous.state.gladiators;
      facing[side] = side === "A" ? toward(a.pos, b.pos) : toward(b.pos, a.pos);
    }
  }
  for (const event of turn.events) {
    if (event.turn !== index || !Object.hasOwn(effects, event.kind))
      throw new Error("Invalid event at turn " + String(index));
    if (event.kind === "fire_spread") {
      if (
        typeof event.rings !== "number" ||
        !Number.isInteger(event.rings) ||
        event.rings < rings ||
        event.rings > Math.floor(start.rules.board_size / 2)
      )
        throw new Error("Invalid fire ring count");
      rings = event.rings;
    }
    cues.push({ effect: effects[event.kind], event });
  }
  return { state: turn.state, facing, rings, cues, notes: turn.notes };
}

/** Scene zero is the opening. All further scenes are recorded end-of-turn snapshots. */
export function compileTimeline(input: unknown) {
  const streamed = !!input && typeof input === "object" && "total" in input;
  const replay = validate(input, streamed);
  const total = "total" in replay ? replay.total : replay.result.turn;
  const state = replay.initial_state;
  checkState(replay, state, 0);
  const [a, b] = state.gladiators;
  const opening: Scene = {
    state,
    facing: { A: toward(a.pos, b.pos), B: toward(b.pos, a.pos) },
    rings: 0,
    cues: [],
  };
  const scenes = [opening];
  function extend(turns: Turn[]) {
    if (scenes.length - 1 + turns.length > Math.min(total, replay.rules.max_turns))
      throw new Error("Too many turns");
    // Commit a batch only after every snapshot has been checked.
    let last = scenes.at(-1) ?? opening;
    const batch = turns.map((turn) => {
      last = advance(replay, last, turn);
      return last;
    });
    for (const scene of batch) scenes.push(scene);
    return last;
  }
  const end = extend(replay.turns);
  if ("result" in replay) {
    const hp = replay.result.hp;
    if (end.state.gladiators.some((g, i) => g.hp !== hp[i]))
      throw new Error("Final HP does not match replay result");
  }
  return {
    replay,
    total,
    scenes,
    append(turns: unknown[]) {
      extend(validateBatch(turns));
    },
  };
}
