import { render } from "preact";
import { act } from "preact/test-utils";
import { afterEach, expect, test, vi } from "vitest";
import { api } from "../../api";
import { LiveArmoury, LiveHall } from "./live";

vi.mock("../../api", async (original) => {
  const actual = await original<typeof import("../../api")>();
  return {
    ...actual,
    useLive: (load: () => Promise<unknown>) => ({
      data:
        load === actual.api.session
          ? { role: "team", team: "Maximus" }
          : load === actual.api.team
            ? {
                team: "Maximus",
                disqualified: false,
                submissions_closed: false,
                match_machine_connected: true,
                uploads: [],
                matches: [],
              }
            : {
                elo: [{ rank: 1, name: "Real Team", games: 2, elo: 1200 }],
                checkpoint: null,
                round_one: null,
                bracket: null,
                submissions_closed: false,
              },
      error: null,
      reload: vi.fn(),
    }),
  };
});

let root: HTMLDivElement;
afterEach(() => {
  render(null, root);
  root.remove();
  vi.restoreAllMocks();
});

test("standings show server data and unrevealed rounds stay empty", async () => {
  root = document.createElement("div");
  document.body.append(root);
  await act(() => {
    render(<LiveHall />, root);
  });
  expect(root.textContent).toContain("Real Team");
  await act(() => {
    [...root.querySelectorAll("button")].find((b) => b.textContent === "Bracket")?.click();
  });
  expect(root.textContent).toContain("The bracket opens with the draw");
});

test("a selected ZIP is submitted to the team upload endpoint", async () => {
  root = document.createElement("div");
  document.body.append(root);
  const upload = vi.spyOn(api, "upload").mockResolvedValue({ id: "u1", received: "now" });
  await act(() => {
    render(<LiveArmoury />, root);
  });
  const file = new File(["zip bytes"], "bot.zip", { type: "application/zip" });
  const input = root.querySelector<HTMLInputElement>('input[type="file"]');
  if (!input) throw new Error("ZIP picker missing");
  Object.defineProperty(input, "files", { value: [file], configurable: true });
  await act(() => {
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(async () => {
    [...root.querySelectorAll("button")].find((b) => b.textContent === "Submit bot")?.click();
    await Promise.resolve();
  });
  expect(upload).toHaveBeenCalledExactlyOnceWith(file);
  expect(root.textContent).toContain("Upload received.");
});
