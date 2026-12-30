/** A match followed turn by turn, for devices that may not load it whole: it holds its result. */
import { api } from "../api";
import type { Replay, Viewer } from "../viewer";

const ASK_MS = 1500;
const LIVE_ASK_MS = 500;
const LIVE_JITTER_MS = 200;

export interface Streamed {
  load: () => Promise<Replay>;
  /** Hand the viewer each new turn. */
  feed: (viewer: Viewer, onAppend: () => void) => void;
  stop: () => void;
}

export function streamMatch(id: string, total: number, followLive = false): Streamed {
  let have = 0;
  let stopped = false;
  const over = () => stopped || have >= total;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let wake: (() => void) | undefined;
  const later = () =>
    new Promise<void>((resolve) => {
      wake = resolve;
      // A live turn is published about every 600 ms. Spread polls from
      // spectators who joined together across that interval.
      const delay = followLive ? LIVE_ASK_MS + Math.random() * LIVE_JITTER_MS : ASK_MS;
      timer = setTimeout(resolve, delay);
    });

  return {
    async load() {
      for (;;) {
        try {
          const { start, turns } = await api.stageTurns(id, 0);
          if (!start) throw new Error("The match has no start.");
          have = turns.length;
          return { ...start, turns, total };
        } catch (problem) {
          if (!stopped) await later();
          if (stopped) throw problem;
        }
      }
    },
    feed(viewer, onAppend) {
      let played = have;
      if (followLive) {
        viewer.seek(have);
        viewer.on("turn", ({ turn }) => {
          played = turn;
        });
        viewer.play();
      }
      const ask = async () => {
        while (!over()) {
          await later();
          if (over()) return;
          try {
            const { turns } = await api.stageTurns(id, have);
            if (over()) return;
            if (!turns.length) continue;
            viewer.append(turns);
            have += turns.length;
            // Preserve the animation for new turns. If the line was interrupted,
            // catch up to the last turn rather than replaying a long backlog.
            if (followLive && have - played > 2) viewer.seek(have - 1);
          } catch {
            // The line dropped or the match just ended. The stage says which, so ask again.
            continue;
          }
          onAppend();
        }
      };
      void ask();
    },
    stop() {
      stopped = true;
      clearTimeout(timer);
      wake?.();
    },
  };
}
