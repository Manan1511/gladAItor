import { test, expect, vi } from "vitest";
import { prepareArena, project } from "./arena";
import { golden } from "../replay/fixture";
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

test("the hall retries failed artwork and can reopen a prepared replay offline", async () => {
  const replay = golden();
  const decode = vi.fn().mockResolvedValue(undefined).mockRejectedValueOnce(new Error("offline"));
  const fetchAtlas = vi.fn(() => Promise.resolve(Response.json({})));
  vi.stubGlobal("fetch", fetchAtlas);
  vi.stubGlobal(
    "Image",
    class {
      decode = decode;
    },
  );
  try {
    await expect(prepareArena(replay)).rejects.toThrow("offline");
    const loading = prepareArena(replay);
    expect(prepareArena(replay)).toBe(loading);
    const art = await loading;
    fetchAtlas.mockClear();
    decode.mockClear();
    expect(await prepareArena(replay)).toBe(art);
    expect(fetchAtlas).not.toHaveBeenCalled();
    expect(decode).not.toHaveBeenCalled();
  } finally {
    vi.unstubAllGlobals();
  }
});
