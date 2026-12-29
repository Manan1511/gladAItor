import { render } from "preact";
import { act } from "preact/test-utils";
import { afterEach, expect, test, vi } from "vitest";
import { TvPage } from "./main";

vi.mock("../start", () => ({ start: vi.fn() }));
vi.mock("../../stage/replays", () => ({ keepReplays: vi.fn() }));
vi.mock("../../stage/StageReplay", () => ({
  StageReplay: () => <div data-testid="battle">Battle</div>,
}));
vi.mock("../../stage/clock", () => ({
  useStage: () => ({
    stage: { scene: "idle", match: { id: "one", A: "Red", B: "Blue" } },
    moment: { scene: "idle" },
    now: () => null,
  }),
}));
vi.mock("../../api", () => ({
  api: { standings: vi.fn() },
  useLive: () => ({ data: { round_one: { standings: [] } } }),
}));

const place = document.createElement("div");
afterEach(() => {
  render(null, place);
});

test("battle-only hides standings without restarting the battle and can be reversed", async () => {
  await act(() => {
    render(<TvPage />, place);
  });
  const battle = place.querySelector('[data-testid="battle"]');
  expect(place.textContent).toContain("Round 1");
  const toggle = [...place.querySelectorAll("button")].find((button) =>
    button.textContent.includes("Battle only"),
  );
  expect(toggle).toBeDefined();
  await act(() => {
    toggle?.click();
  });
  expect(place.textContent).not.toContain("Round 1");
  expect(place.querySelector('[data-testid="battle"]')).toBe(battle);
  expect(toggle?.getAttribute("aria-pressed")).toBe("true");
  expect(toggle?.textContent).toBe("Show standings");
  await act(() => {
    toggle?.click();
  });
  expect(place.textContent).toContain("Round 1");
  expect(place.querySelector('[data-testid="battle"]')).toBe(battle);
});
