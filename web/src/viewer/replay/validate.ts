import replay from "../../../../schemas/replay.schema.json";
import action from "../../../../schemas/action.schema.json";
import loadout from "../../../../schemas/loadout.schema.json";
import type { Complete, Turn, Validated } from "./types";

// Interpret the keywords used by the three local schemas. No runtime code
// generation (the production server blocks eval) or remote reference loading.
interface Schema {
  $ref?: string;
  type?: string;
  const?: unknown;
  enum?: unknown[];
  oneOf?: Schema[];
  properties?: Record<string, Schema>;
  required?: string[];
  additionalProperties?: boolean;
  items?: Schema;
  minItems?: number;
  maxItems?: number;
  uniqueItems?: boolean;
  pattern?: string;
  minimum?: number;
}
const refs = new Map<string, Schema>([
  ["action.schema.json", action],
  ["loadout.schema.json", loadout],
]);
for (const [key, value] of Object.entries(replay.$defs)) refs.set("#/$defs/" + key, value);

// The engine leaves event payloads open. Validate the fields that the HUD
// formats or uses for arithmetic before they reach an animation frame.
refs.set("#/$defs/event", {
  ...replay.$defs.event,
  properties: {
    ...replay.$defs.event.properties,
    damage: { type: "integer", minimum: 0 },
    absorbed: { type: "integer", minimum: 0 },
    gift: { enum: ["bread", "helmet", "laurel"] },
    reason: { type: "string" },
    effect: { type: "string" },
  },
});

function problem(schema: Schema, value: unknown, path: string): string | undefined {
  if (schema.$ref) {
    const target = refs.get(schema.$ref);
    if (!target) throw new Error("Missing replay definition " + schema.$ref);
    return problem(target, value, path);
  }
  if (schema.enum && !schema.enum.includes(value)) return path;
  if ("const" in schema && schema.const !== value) return path;
  if (schema.oneOf && schema.oneOf.filter((s) => !problem(s, value, path)).length !== 1)
    return path;
  switch (schema.type) {
    case "integer":
      if (
        typeof value !== "number" ||
        !Number.isInteger(value) ||
        value < (schema.minimum ?? -Infinity)
      )
        return path;
      break;
    case "string":
      if (typeof value !== "string" || (schema.pattern && !new RegExp(schema.pattern).test(value)))
        return path;
      break;
    case "null":
      if (value !== null) return path;
      break;
    case "array": {
      if (
        !Array.isArray(value) ||
        value.length < (schema.minItems ?? 0) ||
        value.length > (schema.maxItems ?? Infinity) ||
        (schema.uniqueItems && new Set(value).size !== value.length)
      )
        return path;
      if (schema.items)
        for (const [i, item] of value.entries()) {
          const error = problem(schema.items, item, `${path}[${i}]`);
          if (error) return error;
        }
      break;
    }
    case "object": {
      if (!value || typeof value !== "object" || Array.isArray(value)) return path;
      for (const key of schema.required ?? [])
        if (!Object.hasOwn(value, key)) return path + "." + key;
      for (const [key, item] of Object.entries(value)) {
        const props = schema.properties;
        if (props && Object.hasOwn(props, key)) {
          const child = props[key];
          if (child) {
            const error = problem(child, item, path + "." + key);
            if (error) return error;
          }
        } else if (schema.additionalProperties === false) return path + "." + key;
      }
      break;
    }
  }
}

const start = Object.fromEntries(
  Object.entries(replay.properties).filter(([key]) => !["result", "meta", "forfeit"].includes(key)),
);
const live: Schema = {
  type: "object",
  properties: {
    ...start,
    total: { oneOf: [{ type: "integer", minimum: 0 }, { const: Infinity }] },
  },
  required: [...Object.keys(start), "total"],
  additionalProperties: false,
};

function check(schema: Schema, value: unknown) {
  const error = problem(schema, value, "replay");
  if (error) throw new Error("Invalid or missing " + error);
}
export function validate(value: unknown, streamed = false): Validated {
  check(streamed ? live : replay, value);
  const data = value as Validated;
  const size = data.rules.board_size;
  if (
    !Number.isInteger(size) ||
    size < 5 ||
    size > 99 ||
    size % 2 !== 1 ||
    !Number.isInteger(data.rules.max_turns) ||
    data.rules.max_turns < 1 ||
    data.rules.max_turns > 10_000
  )
    throw new Error("Invalid replay rules");
  for (const key of [
    "spear_reach",
    "guard_streak_limit",
    "gift_warning_turns",
    "fire_start_turn",
    "fire_ring_interval",
  ]) {
    const value = data.rules[key];
    if (
      typeof value !== "number" ||
      !Number.isInteger(value) ||
      value < (key === "gift_warning_turns" ? 0 : 1) ||
      value > 1_000_000
    )
      throw new Error("Invalid or missing replay.rules." + key);
  }
  const total = "total" in data ? data.total : data.result.turn;
  if (
    (total !== Infinity && total > data.rules.max_turns) ||
    data.turns.length > data.rules.max_turns ||
    data.turns.length > total ||
    (!streamed && data.turns.length !== total)
  )
    throw new Error("Inconsistent replay length");
  return data;
}
export function validateFile(value: unknown): Complete {
  return validate(value) as Complete;
}
export function validateBatch(value: unknown[]): Turn[] {
  check(replay.properties.turns, value);
  return value as Turn[];
}
