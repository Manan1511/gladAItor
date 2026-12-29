import { controls } from "./player/controls";
import { announce, resultTitle, reasons } from "./render/announcer";
import { compileTimeline } from "./replay/timeline";
import { validateFile } from "./replay/validate";
import type { Complete } from "./replay/types";
import { createArena, prepareArena } from "./render/arena";
import { Playback, type BEAT_MS as PLAYER_BEAT_MS } from "./player/playback";
import "./arena.css";

// The server reads this literal to check its clock. TypeScript also checks it
// against the player without making the player import the viewer entry point.
export const BEAT_MS = 600 satisfies typeof PLAYER_BEAT_MS;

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

/** Bound decompression before allocating the full JSON string and parsed objects. */
const MAX_REPLAY_BYTES = 64 * 1024 * 1024;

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
  const gzip = header[0] === 0x1f && header[1] === 0x8b;
  let size = 0;
  const limit = new TransformStream<Uint8Array, Uint8Array>({
    transform(chunk, controller) {
      size += chunk.byteLength;
      if (size > MAX_REPLAY_BYTES) throw new Error("Replay exceeds 64 MiB when unpacked.");
      controller.enqueue(chunk);
    },
  });
  let data: unknown;
  try {
    const stream = gzip
      ? file.stream().pipeThrough(new DecompressionStream("gzip"))
      : file.stream();
    data = await new Response(stream.pipeThrough(limit)).json();
  } catch (error) {
    if (size > MAX_REPLAY_BYTES) throw error;
    if (error instanceof SyntaxError)
      throw new Error("The replay contains invalid JSON.", { cause: error });
    throw new Error("Cannot read the replay. The file may be damaged or incomplete.", {
      cause: error,
    });
  }
  return validateFile(data);
}

/** A hall screen must be able to mount the arena after losing its connection. */
export async function preloadReplay(source: string): Promise<Complete> {
  const replay = await loadReplay(source);
  await prepareArena(replay);
  return replay;
}

export function mountViewer(el: HTMLElement, options: ViewerOptions): Viewer {
  const root = document.createElement("div");
  root.className = "arena-viewer arena-" + options.mode;
  root.hidden = true;
  const counter = document.createElement("span");
  counter.className = "arena-readable";
  const statsPanel = document.createElement("div");
  statsPanel.className = "arena-stats";
  statsPanel.setAttribute("aria-hidden", "true");
  const reduced =
    options.reduceMotion ?? window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let currentNames: Record<Side, string> = { A: "A", B: "B" };
  let lastElapsed = 0;
  let timeline: ReturnType<typeof compileTimeline> | undefined;
  let draw: Awaited<ReturnType<typeof createArena>> | undefined;
  let generation = 0;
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
        lastElapsed = elapsed;
        draw?.(scene, timeline.scenes[turn + 1], elapsed, bar?.motion.checked ?? reduced);
        if (shown !== turn) {
          shown = turn;
          bar?.show(turn, timeline.total);
          if (options.mode === "full") {
            statsPanel.replaceChildren(
              ...scene.state.gladiators.map((f) => {
                const label = document.createElement("span");
                label.textContent = f.side + " · " + String(f.hp) + "/" + String(f.max_hp) + " HP";
                return label;
              }),
            );
          }
          const stats = scene.state.gladiators.map(
            (f) =>
              `${currentNames[f.side]} (${[f.loadout.weapon, f.loadout.shield].filter(Boolean).join(" + ")}) ${f.hp}/${f.max_hp} HP`,
          );
          const result =
            turn === timeline.total && "result" in timeline.replay && options.mode === "full"
              ? timeline.replay.result
              : null;
          const line = result
            ? resultTitle(result, currentNames) + " - " + reasons[result.reason]
            : announce(scene, currentNames);
          const count = Number.isFinite(timeline.total) ? ` of ${timeline.total}` : "";
          counter.textContent = `Turn ${turn}${count}. ${stats.join(" against ")}. ${line}`;
        }
      },
      playing(value) {
        if (bar) bar.toggle.textContent = value ? "Pause" : "Play";
      },
      emit(event, turn, turns) {
        for (const listener of listeners[event]) listener({ turn, turns });
      },
    },
    options.mode === "thumbnail",
  );
  const bar =
    options.mode === "full"
      ? controls(root, playback, reduced, () => {
          const scene = timeline?.scenes[shown];
          if (scene)
            draw?.(scene, timeline?.scenes[shown + 1], lastElapsed, bar?.motion.checked ?? reduced);
        })
      : null;

  return {
    async load(replay, names = { A: "A", B: "B" }) {
      playback.pause();
      const ticket = ++generation;
      const compiled = compileTimeline(replay);
      const canvas = document.createElement("canvas");
      canvas.ariaLabel = "Replay arena";
      const render = await createArena(canvas, compiled.replay, names, options.mode);
      if (ticket !== generation) return;
      root.replaceChildren(canvas, counter);
      if (bar) root.append(statsPanel, bar.bar);
      currentNames = names;
      timeline = compiled;
      draw = render;
      root.hidden = false;
      shown = -1;
      bar?.limit(compiled.scenes.length - 1);
      playback.load(compiled.total, compiled.scenes.length - 1);
    },
    append(more) {
      if (!timeline) throw new Error("Load a replay before appending turns");
      timeline.append(more);
      bar?.limit(timeline.scenes.length - 1);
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
      bar?.speed(to);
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
