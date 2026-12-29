/**
 * STAND-IN for the replay viewer. It shows the names and a turn counter, and keeps time, so
 * the pages can be built now. The viewer owner replaces everything in this folder; the
 * exports below are the contract (docs/plans/webapp-split.md, contract 4).
 */

/** How long one turn lasts at 1x speed. The server uses the same number to keep screens in step. */
export const BEAT_MS = 600;

export type Side = "A" | "B";

/** The parts of a replay the stand-in needs. See schemas/replay.schema.json for the rest. */
export interface Replay {
  loadouts: Record<Side, { weapon: string; shield?: string | null }>;
  turns: unknown[];
  /** How many turns the match has, if `turns` is only the start and `append` brings the rest. */
  total?: number;
}

export interface ViewerOptions {
  /** full: controls. tv: big text, no controls. thumbnail: a small loop that starts by itself. */
  mode: "full" | "tv" | "thumbnail";
  reduceMotion?: boolean;
}

export interface TurnInfo {
  turn: number;
  turns: number;
}

export interface Viewer {
  /** Show a replay, paused before its first turn. Names default to "A" and "B". */
  load(replay: Replay, names?: Record<Side, string>): Promise<void>;
  /** More turns of a live match. Playing waits, without "end", when it has run out of them. */
  append(turns: unknown[]): void;
  play(): void;
  pause(): void;
  seek(turn: number): void;
  setSpeed(speed: number): void;
  /** Listen for each turn shown, or for the end. Returns a function that stops listening. */
  on(event: "turn" | "end", listener: (info: TurnInfo) => void): () => void;
  destroy(): void;
}

/** Fetch or open a `.json.gz` replay. */
export async function loadReplay(source: string | Blob): Promise<Replay> {
  let file: Blob;
  if (typeof source === "string") {
    const response = await fetch(source);
    if (!response.ok) throw new Error("This replay could not be loaded.");
    file = await response.blob();
  } else {
    file = source;
  }
  const text = await new Response(
    file.stream().pipeThrough(new DecompressionStream("gzip")),
  ).text();
  const replay = JSON.parse(text) as Partial<Replay>;
  if (!Array.isArray(replay.turns) || !replay.loadouts) throw new Error("This is not a replay.");
  return replay as Replay;
}

export function mountViewer(el: HTMLElement, options: ViewerOptions): Viewer {
  const title = document.createElement("p");
  const counter = document.createElement("p");
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.textContent = "Play";
  const root = document.createElement("div");
  root.className = "viewer-stand-in";
  root.append(title, counter);
  if (options.mode === "full") root.append(toggle);
  el.append(root);

  const listeners = {
    turn: new Set<(info: TurnInfo) => void>(),
    end: new Set<(info: TurnInfo) => void>(),
  };
  let turn = 0;
  let turns = 0;
  let loaded = 0;
  /** It is playing, but the next turn has not arrived. */
  let waiting = false;
  let speed = 1;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const emit = (event: "turn" | "end") => {
    for (const listener of listeners[event]) listener({ turn, turns });
  };
  const show = () => {
    counter.textContent = Number.isFinite(turns) ? `Turn ${turn} of ${turns}` : `Turn ${turn}`;
  };
  const pause = () => {
    clearTimeout(timer);
    timer = undefined;
    waiting = false;
    toggle.textContent = "Play";
  };
  const next = () => {
    waiting = turn >= loaded;
    if (waiting) {
      timer = undefined;
      return;
    }
    timer = setTimeout(() => {
      turn += 1;
      show();
      emit("turn");
      if (turn < turns) {
        next();
      } else if (options.mode === "thumbnail") {
        turn = 0;
        next();
      } else {
        pause();
        emit("end");
      }
    }, BEAT_MS / speed);
  };
  const play = () => {
    if (timer !== undefined || waiting || turn >= turns) return;
    toggle.textContent = "Pause";
    next();
  };
  toggle.onclick = () => {
    if (timer === undefined && !waiting) play();
    else pause();
  };

  return {
    load(replay, names = { A: "A", B: "B" }) {
      pause();
      turn = 0;
      loaded = replay.turns.length;
      turns = replay.total ?? loaded;
      const side = (s: Side) => `${names[s]} (${replay.loadouts[s].weapon})`;
      title.textContent = `${side("A")} against ${side("B")}`;
      show();
      if (options.mode === "thumbnail") play();
      return Promise.resolve();
    },
    append(more) {
      loaded += more.length;
      if (waiting) next();
    },
    play,
    pause,
    seek(to) {
      const playing = timer !== undefined || waiting;
      pause();
      turn = Math.min(Math.max(Math.trunc(to), 0), loaded);
      show();
      emit("turn");
      if (playing) play();
    },
    setSpeed(to) {
      if (!(to > 0)) throw new RangeError("speed must be above zero");
      speed = to;
      if (timer === undefined) return;
      pause();
      play();
    },
    on(event, listener) {
      listeners[event].add(listener);
      return () => listeners[event].delete(listener);
    },
    destroy() {
      pause();
      listeners.turn.clear();
      listeners.end.clear();
      root.remove();
    },
  };
}
