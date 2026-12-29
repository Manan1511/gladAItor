import { useEffect, useState } from "preact/hooks";
import { Button } from "../../ui";

const HIDE_MS = 4000;

/** Appears when someone moves the mouse or taps, so nothing covers the show in the hall. */
export function Controls({ battleOnly, onToggle }: { battleOnly: boolean; onToggle: () => void }) {
  const [shown, setShown] = useState(true);
  const [full, setFull] = useState(document.fullscreenElement !== null);

  useEffect(() => {
    let timer = setTimeout(hide, HIDE_MS);
    function hide() {
      setShown(false);
    }
    const show = () => {
      setShown(true);
      clearTimeout(timer);
      timer = setTimeout(hide, HIDE_MS);
    };
    const changed = () => {
      setFull(document.fullscreenElement !== null);
    };
    const wakes = ["pointermove", "pointerdown", "keydown"] as const;
    for (const name of wakes) window.addEventListener(name, show);
    document.addEventListener("fullscreenchange", changed);
    return () => {
      clearTimeout(timer);
      for (const name of wakes) window.removeEventListener(name, show);
      document.removeEventListener("fullscreenchange", changed);
    };
  }, []);
  useEffect(keepAwake, []);

  return (
    <nav class={`tv-controls ${shown ? "" : "tv-controls-away"}`} aria-label="Screen">
      <a class="button" href="/">
        Leave
      </a>
      <button
        type="button"
        class="button button-normal"
        aria-pressed={battleOnly}
        onClick={onToggle}
      >
        {battleOnly ? "Show standings" : "Battle only"}
      </button>
      {/* iPhones have no full screen for pages. */}
      {document.fullscreenEnabled && (
        <Button
          onClick={() => {
            const change = full
              ? document.exitFullscreen()
              : document.documentElement.requestFullscreen();
            change.catch(() => undefined);
          }}
        >
          {full ? "Exit full screen" : "Full screen"}
        </Button>
      )}
    </nav>
  );
}

/** Stops the device from going to sleep in the middle of a match, where the browser can. */
function keepAwake() {
  const ask = () => {
    if (document.visibilityState !== "visible" || !("wakeLock" in navigator)) return;
    navigator.wakeLock.request("screen").catch(() => undefined);
  };
  ask();
  document.addEventListener("visibilitychange", ask); // hiding the page ends it
  return () => {
    document.removeEventListener("visibilitychange", ask);
  };
}
