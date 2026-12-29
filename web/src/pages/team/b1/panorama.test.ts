import { describe, expect, it } from "vitest";
import { sample, signPosition, wrap } from "./panorama";

describe("cylindrical room projection", () => {
  it("preserves the illustration at each stop in either direction", () => {
    for (let yaw = -4; yaw <= 4; yaw++) {
      for (const x of [-0.999, -0.6, 0, 0.6, 0.999]) {
        const pixel = sample(x, yaw);
        expect(pixel.room).toBe(wrap(yaw));
        expect(pixel.u).toBeCloseTo((x + 1) / 2, 10);
      }
    }
  });
  it("keeps the sign centred on the same landmark through a turn", () => {
    for (const yaw of [-0.45, -0.2, 0, 0.22, 0.43, 2.77, 3.15]) {
      const x = signPosition(0, yaw);
      expect(sample(x, yaw).u).toBeCloseTo(0.5, 10);
    }
  });
  it("wraps across seams without stretching or dropping a band of texture", () => {
    const coordinate = (x: number, yaw: number) => {
      const pixel = sample(x, yaw);
      return pixel.room + pixel.u;
    };
    for (const yaw of [-0.99, -0.5, -0.2, 0.1, 0.5, 0.77, 1.33, 2.5]) {
      let previous = coordinate(-1, yaw);
      for (let i = 1; i <= 200; i++) {
        const next = coordinate(i / 100 - 1, yaw);
        const scale = wrap(next - previous) * 200;
        expect(scale).toBeGreaterThan(0.89);
        expect(scale).toBeLessThan(1.123);
        previous = next;
      }
    }
  });
});
