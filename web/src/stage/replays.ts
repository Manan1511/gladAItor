/** Replays loaded before they are needed, so a match starts on time and without a connection. */
import { api } from "../api";
import { preloadReplay, type Replay } from "../viewer";

const RETRY_MS = 2000;
const kept = new Map<string, Promise<Replay>>();

/** Load a replay, trying again for as long as it is still wanted. */
export function getReplay(id: string): Promise<Replay> {
  let replay = kept.get(id);
  if (!replay) {
    replay = persist(id);
    kept.set(id, replay);
  }
  return replay;
}

async function persist(id: string): Promise<Replay> {
  for (;;) {
    try {
      return await preloadReplay(api.replayUrl(id));
    } catch (problem) {
      await new Promise((resolve) => setTimeout(resolve, RETRY_MS));
      if (!kept.has(id)) throw problem;
    }
  }
}

/** Load these now and forget the others. */
export function keepReplays(ids: string[]): void {
  for (const id of kept.keys()) if (!ids.includes(id)) kept.delete(id);
  for (const id of ids) getReplay(id).catch(() => undefined);
}
