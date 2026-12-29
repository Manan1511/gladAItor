import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { clip, type SpriteLayout } from "./sprites";

test.each(["axe", "gladius", "spear"])("%s atlas matches the exported animation rows", (weapon) => {
  const layout = JSON.parse(
    readFileSync(`../public/atlas/gladiator-${weapon}.json`, "utf8"),
  ) as SpriteLayout;
  expect(layout.columns).toBe(12);
  expect(clip(layout, "attack").row).toBe(weapon === "axe" ? 2 : 1);
  expect(clip(layout, "walk").row).toBe(weapon === "axe" ? 1 : 2);
  expect(clip(layout, "knockback")).toEqual({ row: 4, start: 0, length: 12 });
  expect(clip(layout, "knockout")).toEqual({ row: 4, start: 5, length: 1 });
  expect(clip(layout, "victory")).toEqual(clip(layout, "idle"));
  if (weapon === "axe") {
    expect(layout.rows).toHaveLength(5);
    expect(() => clip(layout, "block")).toThrow();
  } else {
    expect(clip(layout, weapon === "spear" ? "brace" : "lunge").row).toBe(5);
    expect(clip(layout, "block").row).toBe(6);
  }
});
