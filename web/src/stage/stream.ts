/** A match followed turn by turn, for devices that may not load it whole: it holds its result. */
import { api } from "../api";
import type { Replay, Viewer } from "../viewer";

const ASK_MS = 1500;

export interface Streamed {
  load: () => Promise<Replay>;
  /** Hand the viewer each new turn. */
  feed: (viewer: Viewer) => void;
  stop: () => void;
}

export function streamMatch(id: string, total: number, followLive = false): Streamed {
  let have = 0;
  let stopped = false;
  const over = () => stopped || have >= total;
  let timer: ReturnType<typeof setTimeout> | undefined;
  const later = () =>
    new Promise<void>((resolve) => {
      timer = setTimeout(resolve, followLive ? 300 : ASK_MS);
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
          if (stopped) throw problem;
          await later();
        }
      }
    },
    feed(viewer) {
      if (followLive) viewer.seek(have);
      const ask = async () => {
        while (!over()) {
          await later();
          try {
            const { turns } = await api.stageTurns(id, have);
            if (over()) return;
            have += turns.length;
            if (turns.length > 0) {
              viewer.append(turns);
              if (followLive) viewer.seek(have);
            }
          } catch {
            // The line dropped or the match just ended. The stage says which, so ask again.
          }
        }
      };
      void ask();
    },
    stop() {
      stopped = true;
      clearTimeout(timer);
    },
  };
}
