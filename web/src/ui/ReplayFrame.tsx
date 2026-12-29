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
    const place = placeRef.current;
    if (!place) return;
    const target = document.createElement("div");
    place.append(target);
    const isCurrent = () => target.parentElement === place;
    const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const viewer = mountViewer(target, { mode, reduceMotion });
    const start = async () => {
      setState("loading");
      try {
        const replay = await (loadRef.current?.(id) ?? loadReplay(api.replayUrl(id)));
        if (!isCurrent()) return;
        await viewer.load(replay, { A, B });
        if (!isCurrent()) return;
        setState("ready");
        readyRef.current?.(viewer);
      } catch {
        if (isCurrent()) setState("failed");
      }
    };
    void start();
    return () => {
      target.remove();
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
