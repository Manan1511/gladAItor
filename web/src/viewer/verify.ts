import { BEAT_MS, loadReplay, mountViewer } from ".";

/** Browser-only regression check. Compare real canvas pixels within one run so
 * the check works with different browser rasterizers and replacement art. */
export async function verifyReplays(
  host: HTMLElement,
  samples: HTMLOptionsCollection,
  status: HTMLElement,
) {
  const viewer = mountViewer(host, { mode: "full", reduceMotion: false });
  const speed = 8;
  viewer.setSpeed(speed);
  let completed = 0;
  try {
    for (const sample of samples) {
      status.textContent = `Checking ${sample.text} (${completed + 1} of ${samples.length})`;
      const replay = await loadReplay(sample.value);
      await viewer.load(replay);
      const canvas = host.querySelector("canvas");
      if (!canvas) throw new Error("Missing arena canvas");
      const total = replay.turns.length;
      const middle = Math.ceil(total / 2);
      const snapshots = new Map([[0, canvas.toDataURL()]]);
      let shown = 0;
      if (total) {
        await new Promise<void>((resolve, reject) => {
          const timeout = setTimeout(
            () => {
              reject(new Error("Playback stalled"));
            },
            5000 + (total * BEAT_MS) / speed,
          );
          const offTurn = viewer.on("turn", ({ turn }) => {
            if (turn !== ++shown) reject(new Error("Unexpected turn " + String(turn)));
            if (turn === middle || turn === total) snapshots.set(turn, canvas.toDataURL());
          });
          const offEnd = viewer.on("end", () => {
            clearTimeout(timeout);
            offTurn();
            offEnd();
            if (shown !== total) reject(new Error("Playback ended early"));
            else resolve();
          });
          viewer.play();
        });
      }
      for (const [turn, pixels] of snapshots) {
        viewer.seek(turn);
        if (canvas.toDataURL() !== pixels)
          throw new Error("Pixels changed at turn " + String(turn));
      }
      completed++;
    }
    status.textContent = `Passed playback and pixel checks for ${completed} replays.`;
  } catch (error) {
    status.textContent += " failed. " + String(error);
  } finally {
    viewer.destroy();
  }
}
