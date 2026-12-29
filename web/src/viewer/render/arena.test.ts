import { test, expect } from "vitest";
import { project } from "./arena";
import geometry from "../../../art/geometry.json";

test("perspective matches the measured floor corners and widens towards the front", () => {
  const { topLeft, topRight, bottomLeft, bottomRight } = geometry.floor;
  for (const [index, point] of [topLeft, topRight, bottomLeft, bottomRight].entries()) {
    const [x, y] = project(index % 2, Math.floor(index / 2));
    expect(x).toBeCloseTo(Number(point[0]));
    expect(y).toBeCloseTo(Number(point[1]));
  }
  expect(project(1, 1)[0] - project(0, 1)[0]).toBeGreaterThan(project(1, 0)[0] - project(0, 0)[0]);
  expect(project(0.5, 0.5)[1]).toBeLessThan((project(0, 1)[1] + project(0, 0)[1]) / 2);
});
