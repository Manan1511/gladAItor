import { useEffect, useRef, useState } from "preact/hooks";
import { api, type Match } from "../api";
import { loadReplay, mountViewer, type Replay, type Viewer, type ViewerOptions } from "../viewer";
import { Loading, Notice } from "./basics";

/** Loads a match's replay and mounts the viewer. Use `onReady` to play, seek or listen. */
export function ReplayFrame(props: {
  match: Pick<Match, "id" | "A" | "B">;
  mode: ViewerOptions["mode"];
  onReady?: (viewer: Viewer) => void;
  /** Where the replay comes from, for a page that loads it ahead of time. */
  load?: (id: string) => Promise<Replay>;
}) {
  const { mode } = props;
  const { id, A, B } = props.match;
  const placeRef = useRef<HTMLDivElement>(null);
  const readyRef = useRef(props.onReady);
  const loadRef = useRef(props.load);
  const [state, setState] = useState<"loading" | "ready" | "failed">("loading");

  useEffect(() => {
    readyRef.current = props.onReady;
    loadRef.current = props.load;
  });

  useEffect(() => {
    if (!placeRef.current) return;
    let gone = false;
    const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const viewer = mountViewer(placeRef.current, { mode, reduceMotion });
    const start = async () => {
      setState("loading");
      try {
        const replay = await (loadRef.current?.(id) ?? loadReplay(api.replayUrl(id)));
        if (gone) return;
        await viewer.load(replay, { A, B });
        setState("ready");
        readyRef.current?.(viewer);
      } catch {
        if (!gone) setState("failed");
      }
    };
    void start();
    return () => {
      gone = true;
      viewer.destroy();
    };
  }, [id, A, B, mode]);

  return (
    <div class="replay-frame">
      {state === "loading" && <Loading>Opening the gates…</Loading>}
      {state === "failed" && <Notice tone="error">This replay could not be loaded.</Notice>}
      <div ref={placeRef} hidden={state !== "ready"} />
    </div>
  );
}
