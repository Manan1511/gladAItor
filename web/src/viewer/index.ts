import { compileTimeline } from "./replay/timeline";
import { validateFile } from "./replay/validate";
import type { Complete } from "./replay/types";
import { createArena } from "./render/arena";
import "./arena.css";

/** How long one turn lasts at 1x speed. The server uses the same number to keep screens in step. */
export const BEAT_MS = 600;

export type Side = "A" | "B";

/** Stage streams arrive untyped until the viewer validates them. */
export type Replay =
  | Complete
  | {
      loadouts: Record<Side, { weapon: string; shield?: string | null }>;
      turns: unknown[];
      total: number;
    };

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
export async function loadReplay(source: string | Blob): Promise<Complete> {
  let file: Blob;
  if (typeof source === "string") {
    const response = await fetch(source);
    if (!response.ok) throw new Error("This replay could not be loaded.");
    file = await response.blob();
  } else {
    file = source;
  }
  // Hosts such as Vite may have already decoded Content-Encoding: gzip.
  const header = new Uint8Array(await file.slice(0, 2).arrayBuffer());
  const text =
    header[0] === 0x1f && header[1] === 0x8b
      ? await new Response(file.stream().pipeThrough(new DecompressionStream("gzip"))).text()
      : await file.text();
  return validateFile(JSON.parse(text));
}

export function mountViewer(el: HTMLElement, options: ViewerOptions): Viewer {
  const title = document.createElement("p");
  const counter = document.createElement("p");
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.textContent = "Play";
  const root = document.createElement("div");
  root.className = "arena-viewer arena-" + options.mode;
  root.hidden = true;

  const bar = document.createElement("div");
  const scrub = document.createElement("input");
  scrub.type = "range";
  scrub.min = "0";
  scrub.ariaLabel = "Replay turn";
  let timeline: ReturnType<typeof compileTimeline> | undefined;
  let draw: Awaited<ReturnType<typeof createArena>> | undefined;
  let generation = 0;
  root.append(title, bar);
  if (options.mode === "full") bar.append(toggle, scrub);
  bar.append(counter);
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
    const scene = timeline?.scenes[turn];
    if (scene) draw?.(scene);
    scrub.max = String(loaded);
    scrub.value = String(turn);
    counter.textContent = `Turn ${turn} of ${turns}`;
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
        show();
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
    if (timer === undefined && !waiting) {
      if (turn === turns) viewer.seek(0);
      play();
    } else pause();
  };

  const viewer: Viewer = {
    async load(replay, names = { A: "A", B: "B" }) {
      pause();
      const ticket = ++generation;
      const compiled = compileTimeline(replay);
      const canvas = document.createElement("canvas");
      canvas.ariaLabel = "Replay arena";
      const render = await createArena(canvas, compiled.replay);
      if (ticket !== generation) return;
      pause();
      root.replaceChildren(title, canvas, bar);
      timeline = compiled;
      draw = render;
      root.hidden = false;
      turn = 0;
      loaded = compiled.scenes.length - 1;
      turns = compiled.total;
      const side = (s: Side) => {
        const { weapon, shield } = replay.loadouts[s];
        return `${names[s]} (${[weapon, shield].filter(Boolean).join(" + ")})`;
      };
      title.textContent = `${side("A")} against ${side("B")}`;
      show();
      if (options.mode === "thumbnail") play();
    },
    append(more) {
      if (!timeline) throw new Error("Load a replay before appending turns");
      timeline.append(more);
      loaded = timeline.scenes.length - 1;
      scrub.max = String(loaded);
      if (waiting) next();
    },
    play,
    pause,
    seek(to) {
      if (Number.isNaN(to)) return;
      const playing = timer !== undefined || waiting;
      pause();
      turn = Math.min(Math.max(Math.trunc(to), 0), loaded);
      show();
      emit("turn");
      if (playing) play();
    },
    setSpeed(to) {
      if (!Number.isFinite(to) || !(to > 0)) throw new RangeError("speed must be above zero");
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
      generation++;
      listeners.turn.clear();
      listeners.end.clear();
      root.remove();
    },
  };
  scrub.oninput = () => {
    viewer.seek(scrub.valueAsNumber);
  };
  return viewer;
}
