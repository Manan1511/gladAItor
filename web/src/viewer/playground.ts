import { clip, drawGladiator, loadGladiator, type Facing, type Gladiator } from "./sprites";
import "./dev.css";

function get(id: string) {
  const element = document.getElementById(id);
  if (!element) throw new Error(`Missing #${id}`);
  return element;
}

const team = get("team") as HTMLSelectElement;
const weapon = get("weapon") as HTMLSelectElement;
const shield = get("shield") as HTMLSelectElement;
const animation = get("animation") as HTMLSelectElement;
const facing = get("facing") as HTMLSelectElement;
const background = get("background") as HTMLSelectElement;
const scale = get("scale") as HTMLSelectElement;
const anchor = get("anchor") as HTMLInputElement;
const fps = get("fps") as HTMLInputElement;
const play = get("play") as HTMLButtonElement;
const prev = get("prev") as HTMLButtonElement;
const next = get("next") as HTMLButtonElement;
const frames = get("frames");
const status = get("status");
const arena = new Image();
arena.src = "/atlas/arena.png";
const context = document.querySelector("canvas")?.getContext("2d");
if (!context) throw new Error("Canvas unavailable");
const ctx = context;

let sprite: Gladiator | undefined;
let frame = 0;
let playing = !matchMedia("(prefers-reduced-motion: reduce)").matches;
let last = performance.now();
let request = 0;
let previousShield = shield.value;

function paint() {
  if (!sprite) return;
  const { row, start } = clip(sprite.layout, animation.value);
  const zoom = Number(scale.value);
  // The tallest source cells need a little more room at maximum zoom.
  const height = Math.max(351, 96 * zoom);
  if (ctx.canvas.height !== height) ctx.canvas.height = height;
  ctx.imageSmoothingEnabled = false;
  ctx.fillStyle = "#241c1b";
  ctx.fillRect(0, 0, 624, height);
  if (background.value === "Arena") {
    ctx.drawImage(
      arena,
      312 - 312 * zoom,
      Math.min(0, height / 2 - 120 * zoom),
      624 * zoom,
      351 * zoom,
    );
  } else if (background.value === "Grid") {
    ctx.fillStyle = "#382d28";
    for (let y = 0; y < height; y += 16)
      for (let x = y % 32; x < 624; x += 32) ctx.fillRect(x, y, 16, 16);
  }
  const foot = Math.round(height / 2) + 20 * zoom;
  ctx.fillStyle = "#200f0d66";
  ctx.fillRect(312 - 14 * zoom, foot - zoom, 28 * zoom, 2 * zoom);
  drawGladiator(ctx, sprite, facing.value as Facing, row, start + frame, 312, foot, zoom);
  if (anchor.checked) {
    ctx.fillStyle = "#4cfff4";
    ctx.fillRect(300, foot, 25, 1);
    ctx.fillRect(312, foot - 12, 1, 25);
  }
  get("position").textContent = `Frame ${start + frame + 1} / ${sprite.layout.columns}`;
  for (const [i, button] of Array.from(frames.children).entries())
    button.setAttribute("aria-pressed", String(i === frame));
}

function select(index: number, run: boolean) {
  playing = run;
  last = performance.now();
  frame = index;
  play.textContent = play.disabled ? "Held" : playing ? "Pause" : "Play";
  paint();
}

function showClip() {
  if (!sprite) return;
  const { row, start, length } = clip(sprite.layout, animation.value);
  prev.disabled = next.disabled = play.disabled = length === 1;
  frames.replaceChildren();
  for (let i = 0; i < length; i++) {
    const button = document.createElement("button");
    button.ariaLabel = `Show frame ${start + i + 1}`;
    button.onclick = () => {
      select(i, false);
    };
    const cell = document.createElement("canvas");
    cell.width = 136;
    cell.height = 96;
    const thumb = cell.getContext("2d");
    if (thumb) drawGladiator(thumb, sprite, facing.value as Facing, row, start + i, 68, 68);
    button.append(cell);
    frames.append(button);
  }
  status.textContent = `Row ${row + 1} · ${animation.value === "victory" ? "Idle loop" : length === 1 ? "Knockback held at frame 6" : sprite.layout.rows[row]}${facing.value === "left" ? " · Mirrored" : ""}`;
  select(0, playing);
}

async function reload() {
  const ticket = ++request;
  if (!shield.disabled) previousShield = shield.value;
  shield.disabled = weapon.value === "Axe";
  shield.value = shield.disabled ? "None" : previousShield;
  sprite = undefined;
  frames.replaceChildren();
  ctx.clearRect(0, 0, 624, ctx.canvas.height);
  status.textContent = "Loading artwork…";
  try {
    const [loaded] = await Promise.all([
      loadGladiator(team.value, weapon.value, shield.value),
      arena.decode(),
    ]);
    if (ticket !== request) return;
    sprite = loaded;
    const current = animation.value;
    const names = [...sprite.layout.rows, "knockout", "victory"];
    animation.replaceChildren(
      ...names.map((name) => new Option(name.charAt(0).toUpperCase() + name.slice(1), name)),
    );
    animation.value = names.includes(current) ? current : "idle";
    showClip();
  } catch {
    if (ticket === request)
      status.textContent = "Cannot load artwork. Check the generated files in web/public/atlas.";
  }
}

let animationFrame: number;
function tick(now: number) {
  if (sprite && playing && !play.disabled) {
    const interval = 1000 / fps.valueAsNumber;
    const steps = Math.floor((now - last) / interval);
    if (steps > 0) {
      frame = (frame + steps) % frames.childElementCount;
      last += steps * interval;
      paint();
    }
  }
  animationFrame = requestAnimationFrame(tick);
}

for (const control of [team, weapon, shield]) control.onchange = () => void reload();
animation.onchange = facing.onchange = showClip;
scale.onchange = background.onchange = anchor.onchange = paint;
fps.oninput = () => {
  get("rate").textContent = `${fps.value} FPS`;
  last = performance.now();
};
play.onclick = () => {
  select(frame, !playing);
};
function step(amount: number) {
  const count = frames.childElementCount;
  if (count) select((frame + amount + count) % count, false);
}
prev.onclick = () => {
  step(-1);
};
next.onclick = () => {
  step(1);
};
export function showPlayground(visible: boolean) {
  cancelAnimationFrame(animationFrame);
  if (!visible) return;
  if (!sprite) void reload();
  last = performance.now();
  animationFrame = requestAnimationFrame(tick);
}
