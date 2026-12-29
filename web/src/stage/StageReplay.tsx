import { useCallback, useEffect, useRef, useState } from "preact/hooks";
import type { Stage, StageMatch } from "../api";
import { ReplayFrame } from "../ui";
import { BEAT_MS, type Viewer } from "../viewer";
import type { Moment } from "./clock";
import { getReplay } from "./replays";
import { streamMatch } from "./stream";

/** Turns a screen may be off before it jumps. */
const DRIFT = 1.5;

/** The viewer, kept on the turn the server's clock says. Give it a key per match. */
export function StageReplay(props: { match: StageMatch; stage: Stage; now: () => Moment | null }) {
  const { match, stage, now } = props;
  const viewerRef = useRef<Viewer | null>(null);
  const turnRef = useRef(0);
  const [stream] = useState(() =>
    stage.streamed && stage.scene !== "idle"
      ? streamMatch(match.id, stage.live ? Infinity : stage.turns, stage.live)
      : null,
  );
  const startRef = useRef<ReturnType<typeof setTimeout>>(undefined);

  const follow = useCallback(
    (jump: boolean) => {
      const viewer = viewerRef.current;
      const moment = now();
      if (!viewer || !moment || stage.live) return;
      if (!stage.playing) {
        clearTimeout(startRef.current);
        viewer.pause();
        const turn = Math.floor(moment.turn);
        if (jump || turn !== turnRef.current) viewer.seek(turn);
      } else if (jump || Math.abs(moment.turn - turnRef.current) > DRIFT) {
        // Show the coming turn and start on its beat, so that two screens change together.
        clearTimeout(startRef.current);
        const turn = Math.ceil(moment.turn);
        viewer.pause();
        viewer.setSpeed(stage.speed);
        viewer.seek(turn);
        const wait = ((turn - moment.turn) * BEAT_MS) / stage.speed;
        startRef.current = setTimeout(() => {
          viewer.play();
        }, wait);
      }
    },
    [now, stage.live, stage.playing, stage.speed],
  );
  const followRef = useRef(follow);
  const lastRef = useRef("");

  useEffect(() => {
    followRef.current = follow;
    const pace = `${stage.playing} ${stage.speed}`;
    follow(pace !== lastRef.current);
    lastRef.current = pace;
  }, [follow, stage.playing, stage.speed]);

  useEffect(
    () => () => {
      stream?.stop();
      clearTimeout(startRef.current);
      viewerRef.current = null;
    },
    [stream],
  );

  return (
    <ReplayFrame
      match={match}
      mode="tv"
      load={stream?.load ?? getReplay}
      onReady={(viewer) => {
        viewerRef.current = viewer;
        stream?.feed(viewer, () => {
          followRef.current(false);
        });
        viewer.on("turn", ({ turn }) => {
          // A seek beyond a delayed stream reports the same last available
          // turn. Wait for the next batch instead of seeking in a loop.
          if (turn === turnRef.current) return;
          turnRef.current = turn;
          // Not from inside the viewer's own step.
          queueMicrotask(() => {
            followRef.current(false);
          });
        });
        followRef.current(true);
      }}
    />
  );
}
