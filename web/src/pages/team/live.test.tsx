import { render } from "preact";
import { useState } from "preact/hooks";
import type { HallTab, ArenaTab } from "./navigation";
import { act } from "preact/test-utils";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api, ApiError, type TeamPage } from "../../api";
import { LiveArena, LiveArmoury, LiveHall, LiveSignIn } from "./live";

const mocks = vi.hoisted(() => {
  const teamData: TeamPage = {
    team: "Maximus",
    disqualified: false,
    submissions_closed: false,
    match_machine_connected: true,
    uploads: [],
    matches: [],
  };
  return {
    loaded: vi.fn<(load: () => Promise<unknown>) => void>(),
    teamData,
    teamError: null as Error | null,
  };
});

vi.mock("../../api", async (original) => {
  const actual = await original<typeof import("../../api")>();
  return {
    ...actual,
    useLive: (load: () => Promise<unknown>) => {
      mocks.loaded(load);
      return {
        data:
          load === actual.api.runCheckpointMatches
            ? []
            : load === actual.api.team
              ? mocks.teamData
              : {
                  elo: [{ rank: 1, name: "Real Team", games: 2, elo: 1200 }],
                  checkpoint: null,
                  round_one: null,
                  bracket: null,
                  submissions_closed: false,
                },
        error: load === actual.api.team ? mocks.teamError : null,
        reload: vi.fn(),
      };
    },
  };
});

let root: HTMLDivElement;
beforeEach(() => {
  root = document.createElement("div");
  document.body.append(root);
});

afterEach(() => {
  render(null, root);
  root.remove();
  vi.restoreAllMocks();
  mocks.loaded.mockClear();
  mocks.teamData.team = "Maximus";
  mocks.teamData.uploads = [];
  mocks.teamError = null;
});

test("standings show server data and unrevealed rounds stay empty", async () => {
  await act(() => {
    function Hall() {
      const [tab, setTab] = useState<HallTab>("practice");
      return <LiveHall tab={tab} onTabChange={setTab} />;
    }
    render(<Hall />, root);
  });
  expect(root.textContent).toContain("Real Team");
  await act(() => {
    [...root.querySelectorAll("button")].find((b) => b.textContent === "Bracket")?.click();
  });
  expect(root.textContent).toContain("The bracket opens with the draw");
});

test("a selected ZIP is submitted to the team upload endpoint", async () => {
  let receive!: (value: { id: string; received: string }) => void;
  const upload = vi.spyOn(api, "upload").mockReturnValue(
    new Promise((resolve) => {
      receive = resolve;
    }),
  );
  await act(() => {
    render(<LiveArmoury team="Maximus" onUnauthorized={vi.fn()} />, root);
  });
  const file = new File(["zip bytes"], "bot.zip", { type: "application/zip" });
  const input = root.querySelector<HTMLInputElement>('input[type="file"]');
  if (!input) throw new Error("ZIP picker missing");
  Object.defineProperty(input, "files", { value: [file], configurable: true });
  await act(() => {
    input.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await act(() => {
    const form = root.querySelector("form");
    form?.dispatchEvent(new Event("submit", { cancelable: true }));
    form?.dispatchEvent(new Event("submit", { cancelable: true }));
  });
  expect(upload).toHaveBeenCalledExactlyOnceWith(file);
  expect(root.textContent).toContain("Uploading");
  await act(async () => {
    receive({ id: "u1", received: "now" });
    await Promise.resolve();
  });
  expect(root.textContent).toContain("Upload received.");
});

test("team sign-in guards duplicate submits and retains fields after a refusal", async () => {
  let refuse!: (why: Error) => void;
  const signIn = vi.spyOn(api, "signInTeam").mockReturnValue(
    new Promise((_, reject) => {
      refuse = reject;
    }),
  );
  await act(() => {
    render(<LiveSignIn session={{ role: "public", team: null }} />, root);
  });
  const [name, code] = root.querySelectorAll("input");
  if (!name || !code) throw new Error("Team fields missing");
  await act(() => {
    name.value = "Maximus";
    name.dispatchEvent(new Event("input"));
    code.value = "wrong";
    code.dispatchEvent(new Event("input"));
  });
  await act(() => {
    const form = root.querySelector("form");
    form?.dispatchEvent(new Event("submit", { cancelable: true }));
    form?.dispatchEvent(new Event("submit", { cancelable: true }));
  });
  expect(signIn).toHaveBeenCalledExactlyOnceWith("Maximus", "wrong");
  await act(async () => {
    refuse(new ApiError(429, "Too many attempts"));
    await Promise.resolve();
  });
  expect(root.querySelector('[role="alert"]')?.textContent).toContain("Too many attempts");
  expect(code.value).toBe("wrong");
  expect(root.querySelector("button")?.disabled).toBe(false);
});

test("Arena mounts only the selected dataset and discards the previous tab's view", async () => {
  await act(() => {
    function Arena() {
      const [tab, setTab] = useState<ArenaTab>("own");
      return <LiveArena team="Maximus" onUnauthorized={vi.fn()} tab={tab} onTabChange={setTab} />;
    }
    render(<Arena />, root);
  });
  expect(new Set(mocks.loaded.mock.calls.map(([load]) => load))).toEqual(new Set([api.team]));
  mocks.loaded.mockClear();
  await act(() => {
    [...root.querySelectorAll("button")]
      .find((button) => button.textContent === "Checkpoint")
      ?.click();
  });
  expect(new Set(mocks.loaded.mock.calls.map(([load]) => load))).toEqual(
    new Set([api.runCheckpointMatches]),
  );
});

test("an expired team session hides cached private data and triggers session resolution", async () => {
  const onUnauthorized = vi.fn();
  const page = <LiveArmoury team="Maximus" onUnauthorized={onUnauthorized} />;
  await act(() => {
    render(page, root);
  });
  expect(root.textContent).toContain("Maximus");
  await act(() => {
    mocks.teamError = new ApiError(401, "sign in as a team first");
    render(<LiveArmoury team="Maximus" onUnauthorized={onUnauthorized} />, root);
  });
  expect(onUnauthorized).toHaveBeenCalledOnce();
  expect(root.textContent).not.toContain("Maximus");
  expect(root.querySelector('input[type="file"]')).toBeNull();
});

test("an invalid replacement cannot submit the previously selected archive", async () => {
  const upload = vi.spyOn(api, "upload");
  await act(() => {
    render(<LiveArmoury team="Maximus" onUnauthorized={vi.fn()} />, root);
  });
  const input = root.querySelector('input[type="file"]');
  if (!input) throw new Error("ZIP picker missing");
  for (const file of [new File(["zip bytes"], "bot.zip"), new File([], "replacement.zip")]) {
    Object.defineProperty(input, "files", { value: [file], configurable: true });
    await act(() => {
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
  }
  expect(root.querySelector('[role="alert"]')?.textContent).toContain("selected file is empty");
  expect(root.textContent).not.toContain("bot.zip");
  expect(root.querySelector("button[type=submit]:disabled")).not.toBeNull();
  await act(() => {
    root.querySelector("form")?.dispatchEvent(new Event("submit", { cancelable: true }));
  });
  expect(upload).not.toHaveBeenCalled();
});

test("an Arena response for a different team triggers session resolution", async () => {
  mocks.teamData.team = "Crixus";
  const onUnauthorized = vi.fn();
  await act(() => {
    render(
      <LiveArena team="Maximus" onUnauthorized={onUnauthorized} tab="own" onTabChange={vi.fn()} />,
      root,
    );
  });
  expect(onUnauthorized).toHaveBeenCalledOnce();
  expect(root.textContent).toContain("Sign in again to see your matches.");
});

test("archive and practice failure states stay separate from acceptance and completion", async () => {
  await act(() => {
    mocks.teamData.uploads = [
      {
        id: "u1",
        received: "",
        sha256: "",
        size: 40,
        status: "received",
        reason: "",
        version: null,
        weapon: null,
        steps: {
          submit: { state: "failed", done: 0, total: null, ahead: null },
          practice: { state: "cancelled", done: 0, total: null, ahead: null },
        },
      },
    ];
    render(<LiveArmoury team="Maximus" onUnauthorized={vi.fn()} />, root);
  });
  expect(root.textContent).toContain("Validation job failed");
  expect(root.textContent).toContain("Practice cancelled");
  expect(root.textContent).not.toContain("accepted");
});
