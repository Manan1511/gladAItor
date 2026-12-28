/** Follows the stage between two answers from the server, so a lost line stops nothing. */
import { useCallback, useEffect, useState } from "preact/hooks";
import { api, useLive, type Scene, type Stage } from "../api";
import { BEAT_MS } from "../viewer";

const REDRAW_MS = 250;
/** Ask a little after a scene ends, when the server has moved on. */
const AFTER_MS = 250;

export interface Moment {
  scene: Scene;
  /** Turns played, with a fraction. */
  turn: number;
}

/** Where the stage is `seconds` after the server described it. */
export function project(stage: Stage, seconds: number): Moment {
  const { scene, turn, ends_in: left, speed } = stage;
  if (!stage.playing) return { scene, turn };
  const turnAt = (from: number, since: number) =>
    Math.min(from + (since * speed * 1000) / BEAT_MS, stage.turns);

  if (scene === "idle") return { scene, turn: turnAt(turn, seconds) };
  if (scene === "match") {
    if (left !== null && seconds >= left) return { scene: "result", turn: stage.turns };
    return { scene, turn: turnAt(turn, seconds) };
  }
  if (scene === "intro" && left !== null && seconds >= left) {
    const since = seconds - left;
    if (since * speed >= stage.match_seconds) return { scene: "result", turn: stage.turns };
    return { scene: "match", turn: turnAt(0, since) };
  }
  return { scene, turn };
}

interface Heard {
  stage: Stage;
  at: number;
}
const listen = async (): Promise<Heard> => ({ stage: await api.stage(), at: performance.now() });

/** The stage now. `now()` gives the exact moment; `moment` is redrawn a few times a second. */
export function useStage() {
  const { data, error, reload } = useLive(listen);
  const [time, setTime] = useState(0);

  useEffect(() => {
    const timer = setInterval(() => {
      setTime(performance.now());
    }, REDRAW_MS);
    return () => {
      clearInterval(timer);
    };
  }, []);

  useEffect(() => {
    const left = data?.stage.ends_in ?? null;
    if (left === null) return;
    const timer = setTimeout(reload, left * 1000 + AFTER_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [data, reload]);

  const now = useCallback(
    () => (data ? project(data.stage, (performance.now() - data.at) / 1000) : null),
    [data],
  );
  const moment = data ? project(data.stage, Math.max(time - data.at, 0) / 1000) : null;
  return { stage: data?.stage ?? null, moment, now, error, reload };
}
