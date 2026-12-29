import { expect, test } from "vitest";
import { golden } from "../replay/fixture";
import { compileTimeline } from "../replay/timeline";
import { announce, reasons, resultTitle } from "./announcer";
import { fireWarning, ringOf } from "./environment";
import { readiness } from "./hud";
import { noise } from "./pixels";
import { shake } from "./effects";

const names = { A: "Red", B: "Blue" };
const replay = golden();
const timeline = compileTimeline(replay);
function at(turn: number) {
  const scene = timeline.scenes[turn];
  if (!scene) throw new Error("Missing turn");
  return scene;
}

test("the next fire ring warns for three turns and the centre remains safe", () => {
  for (const size of [5, 13, 19]) {
    const last = Math.floor(size / 2);
    expect(ringOf(last, last, size)).toBe(last);
    expect(ringOf(size - 1, last, size)).toBe(0);
    expect(ringOf(1, last, size)).toBe(1);
    const rules = { ...replay.rules, board_size: size, fire_start_turn: 20, fire_ring_interval: 7 };
    expect(fireWarning(rules, 23, 1)).toBe(false);
    expect(fireWarning(rules, 24, 1)).toBe(true);
    expect(fireWarning(rules, 26, 1)).toBe(true);
    expect(fireWarning(rules, 27, 1)).toBe(false);
    expect(fireWarning(rules, 20 + 7 * last - 1, last)).toBe(false);
  }
  expect(at(79).rings).toBe(0);
  expect(at(80).rings).toBe(1);
  expect(at(100).rings).toBe(3);
});

test("the announcer follows countdown, landing, pickup and knockout", () => {
  expect(announce(at(6), names)).toMatch(/bread/);
  for (const turn of [7, 8, 9])
    expect(announce(at(turn), names)).toContain("lands in " + String(10 - turn));
  expect(announce(at(10), names)).toMatch(/lands on the sand/);
  expect(announce(at(12), names)).toBe("Red picks up bread!");
  expect(announce(at(131), names)).toBe("Blue is knocked out!");
});

test("cooldowns refer to the next playable turn", () => {
  expect(readiness(at(0).state.gladiators[0], 0)).toBe("AXE READY");
  expect(readiness(at(1).state.gladiators[0], 1)).toBe("AXE 1T");
  expect(readiness(at(2).state.gladiators[0], 2)).toBe("AXE READY");
});

test("heavy impacts shake only during contact and particle offsets are seeded", () => {
  const strike = {
    ...at(1),
    cues: [
      {
        effect: "hit" as const,
        event: { turn: 1, kind: "attack_hit" as const, side: "A" as const, damage: 18 },
      },
    ],
  };
  expect(shake(at(0), strike, 314)).not.toBe(0);
  expect(shake(at(0), strike, 450)).toBe(0);
  expect(shake(at(0), at(1), 314)).toBe(0);
  expect(noise(3, 7)).toBe(noise(3, 7));
  expect(noise(3, 7)).not.toBe(noise(4, 7));
});

test("a forfeit can end early and a tie needs no winner", () => {
  const { result } = golden("forfeit");
  expect(reasons[result.reason]).toBe("Forfeit");
  expect(resultTitle(result, names)).toBe("Red wins!");
  expect(resultTitle({ ...result, winner: null, reason: "tie" }, names)).toBe("Draw");
});
