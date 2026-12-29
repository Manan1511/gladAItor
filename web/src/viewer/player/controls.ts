import type { Playback } from "./playback";

function button(label: string, action: () => void) {
  const el = document.createElement("button");
  el.type = "button";
  el.textContent = label;
  el.onclick = action;
  return el;
}

export function controls(
  root: HTMLElement,
  player: Playback,
  reduced: boolean,
  refresh: () => void,
) {
  const bar = document.createElement("div");
  bar.className = "arena-controls";
  const scrub = document.createElement("input");
  scrub.type = "range";
  scrub.min = "0";
  scrub.ariaLabel = "Replay turn";
  const pace = document.createElement("select");
  pace.ariaLabel = "Playback speed";
  function addSpeed(speed: number) {
    const option = document.createElement("option");
    option.value = String(speed);
    option.textContent = String(speed) + "×";
    pace.append(option);
  }
  for (const speed of [0.25, 0.5, 1, 2, 4]) addSpeed(speed);
  pace.value = "1";
  const jump = document.createElement("input");
  jump.type = "number";
  jump.ariaLabel = "Jump to turn";
  jump.min = "0";
  jump.step = "1";
  const label = document.createElement("label");
  label.append("Turn ", jump);
  const motion = document.createElement("input");
  motion.type = "checkbox";
  motion.checked = reduced;
  const motionLabel = document.createElement("label");
  motionLabel.append(motion, " Reduce motion");
  const toggle = button("Play", () => {
    player.toggle();
  });
  const step = (delta: number) => {
    player.pause();
    player.seek(scrub.valueAsNumber + delta);
  };
  const prev = button("◀", () => {
    step(-1);
  });
  prev.ariaLabel = "Previous turn";
  prev.title = "Previous turn";
  const next = button("▶", () => {
    step(1);
  });
  next.ariaLabel = "Next turn";
  next.title = "Next turn";
  const fullscreen = button("Fullscreen", () => {
    if (document.fullscreenElement === root) void document.exitFullscreen();
    else
      void root
        .requestFullscreen()
        .then(() => {
          root.focus();
        })
        .catch(() => {
          fullscreen.textContent = "Unavailable";
          fullscreen.disabled = true;
        });
  });
  fullscreen.hidden = !document.fullscreenEnabled;
  root.tabIndex = 0;
  root.onkeydown = (event) => {
    if (event.target !== root) return;
    if (event.key === " ") player.toggle();
    else if (event.key === "ArrowLeft") step(-1);
    else if (event.key === "ArrowRight") step(1);
    else return;
    event.preventDefault();
  };
  const sync = () => {
    prev.disabled = scrub.valueAsNumber <= 0;
    next.disabled = scrub.valueAsNumber >= Number(scrub.max);
  };
  const go = () => {
    if (Number.isFinite(jump.valueAsNumber)) {
      player.pause();
      player.seek(jump.valueAsNumber);
    }
    jump.value = scrub.value;
  };
  jump.onchange = go;
  jump.onkeydown = (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      go();
      jump.blur();
    }
    if (e.key === "Escape") {
      jump.value = scrub.value;
      jump.blur();
    }
  };
  pace.onchange = () => {
    player.setSpeed(Number(pace.value));
  };
  scrub.oninput = () => {
    player.seek(scrub.valueAsNumber);
  };
  motion.onchange = refresh;
  bar.append(toggle, prev, scrub, next, label, pace, motionLabel, fullscreen);
  return {
    bar,
    motion,
    toggle,
    speed(value: number) {
      if (!Array.from(pace.options).some((o) => o.value === String(value))) addSpeed(value);
      pace.value = String(value);
    },
    limit(loaded: number) {
      jump.max = scrub.max = String(loaded);
      sync();
    },
    show(turn: number, total: number) {
      toggle.disabled = scrub.disabled = jump.disabled = pace.disabled = total === 0;
      scrub.value = String(turn);
      scrub.setAttribute("aria-valuetext", `Turn ${turn} of ${total}`);
      if (document.activeElement !== jump) jump.value = String(turn);
      sync();
    },
  };
}
