import { compileTimeline } from "./replay/timeline";
import { validateFile } from "./replay/validate";
import type { Complete } from "./replay/types";
import { createArena } from "./render/arena";
import { Playback } from "./player/playback";
import "./arena.css";

export { BEAT_MS } from "./player/playback";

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
  const pace = document.createElement("select");
  pace.ariaLabel = "Playback speed";
  function addSpeed(value: number) {
    const option = document.createElement("option");
    option.value = String(value);
    option.textContent = String(value) + "×";
    pace.append(option);
  }
  for (const value of [0.25, 0.5, 1, 2, 4]) addSpeed(value);
  pace.value = "1";
  let timeline: ReturnType<typeof compileTimeline> | undefined;
  let draw: Awaited<ReturnType<typeof createArena>> | undefined;
  let generation = 0;
  if (options.mode === "full") bar.append(toggle, scrub, pace);
  bar.append(counter);
  el.append(root);

  const listeners = {
    turn: new Set<(info: TurnInfo) => void>(),
    end: new Set<(info: TurnInfo) => void>(),
  };
  let shown = -1;
  const playback = new Playback(
    {
      paint(turn, elapsed) {
        const scene = timeline?.scenes[turn];
        if (!scene || !timeline) return;
        draw?.(scene, timeline.scenes[turn + 1], elapsed);
        if (shown !== turn) {
          shown = turn;
          scrub.value = String(turn);
          counter.textContent = `Turn ${turn} of ${timeline.total}`;
        }
      },
      playing(value) {
        toggle.textContent = value ? "Pause" : "Play";
      },
      emit(event, turn, turns) {
        for (const listener of listeners[event]) listener({ turn, turns });
      },
    },
    options.mode === "thumbnail",
  );
  toggle.onclick = () => {
    playback.toggle();
  };
  pace.onchange = () => {
    playback.setSpeed(Number(pace.value));
  };
  scrub.oninput = () => {
    playback.seek(scrub.valueAsNumber);
  };

  return {
    async load(replay, names = { A: "A", B: "B" }) {
      playback.pause();
      const ticket = ++generation;
      const compiled = compileTimeline(replay);
      const canvas = document.createElement("canvas");
      canvas.ariaLabel = "Replay arena";
      const reduced =
        options.reduceMotion ?? window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const render = await createArena(canvas, compiled.replay, reduced);
      if (ticket !== generation) return;
      root.replaceChildren(title, canvas, bar);
      timeline = compiled;
      draw = render;
      root.hidden = false;
      shown = -1;
      scrub.max = String(compiled.scenes.length - 1);
      const side = (s: Side) => {
        const { weapon, shield } = replay.loadouts[s];
        return `${names[s]} (${[weapon, shield].filter(Boolean).join(" + ")})`;
      };
      title.textContent = `${side("A")} against ${side("B")}`;
      playback.load(compiled.total, compiled.scenes.length - 1);
    },
    append(more) {
      if (!timeline) throw new Error("Load a replay before appending turns");
      timeline.append(more);
      scrub.max = String(timeline.scenes.length - 1);
      playback.append(timeline.scenes.length - 1);
    },
    play() {
      playback.play();
    },
    pause() {
      playback.pause();
    },
    seek(to) {
      playback.seek(to);
    },
    setSpeed(to) {
      playback.setSpeed(to);
      if (options.mode === "full") {
        if (!Array.from(pace.options).some((o) => o.value === String(to))) addSpeed(to);
        pace.value = String(to);
      }
    },
    on(event, listener) {
      listeners[event].add(listener);
      return () => listeners[event].delete(listener);
    },
    destroy() {
      playback.pause();
      generation++;
      listeners.turn.clear();
      listeners.end.clear();
      root.remove();
    },
  };
}
