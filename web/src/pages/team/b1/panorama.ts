// One unit of yaw is a 120-degree room. The camera stays on the cylinder axis.
export const turnMs = 740;
const steps = 14;
const bend = 0.35;
const angle = Math.atan(bend);

export function wrap(room: number) {
  return ((room % 3) + 3) % 3;
}

// A mild, invertible lens. At a stop the two functions cancel exactly.
// The maximum ratio of horizontal scales across the field is 1 + bend².
function ray(x: number) {
  return Math.atan(x * bend) / angle;
}

function plane(direction: number) {
  return Math.tan(direction * angle) / bend;
}

export function sample(x: number, yaw: number) {
  const direction = 2 * yaw + ray(x);
  const room = Math.floor((direction + 1) / 2);
  return { room: wrap(room), u: (1 + plane(direction - 2 * room)) / 2 };
}

export function signPosition(room: number, yaw: number) {
  const distance = room - yaw;
  return plane(2 * (distance - 3 * Math.round(distance / 3)));
}

export function drawTurn(
  canvas: HTMLCanvasElement,
  images: HTMLImageElement[],
  signs: HTMLElement[],
  yaw: number,
) {
  const ctx = canvas.getContext("2d", { alpha: false });
  const source = images[0];
  if (!ctx || !source) return;
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  const aspect = source.naturalWidth / source.naturalHeight;
  const cover = Math.max(w, h * aspect);
  // A source pixel is the smallest useful sample, even on high-DPI screens.
  const ratio = Math.min(window.devicePixelRatio, source.naturalWidth / cover);
  const width = Math.max(1, Math.round(w * ratio));
  const height = Math.max(1, Math.round(h * ratio));
  if (canvas.width !== width) canvas.width = width;
  if (canvas.height !== height) canvas.height = height;
  ctx.imageSmoothingEnabled = false;
  const frame = Math.max(width, height * aspect);
  const frameHeight = frame / aspect;
  const top = (height - frameHeight) / 2;
  for (let x = 0; x < width; x++) {
    const { room, u } = sample((2 * x + 1 - width) / frame, yaw);
    const image = images[room];
    if (!image) continue;
    const column = Math.min(image.naturalWidth - 1, Math.floor(u * image.naturalWidth));
    ctx.drawImage(image, column, 0, 1, image.naturalHeight, x, top, 1, frameHeight);
  }
  signs.forEach((sign, room) => {
    sign.style.left = `${(w + signPosition(room, yaw) * cover) / 2}px`;
  });
}

export function animateTurn(
  container: HTMLElement,
  from: number,
  direction: number,
  finish: () => void,
) {
  const canvas = container.querySelector("canvas");
  if (!canvas?.getContext("2d", { alpha: false })) {
    finish();
    return () => undefined;
  }
  const images = Array.from(container.querySelectorAll<HTMLImageElement>(".room-art"));
  const signs = Array.from(container.querySelectorAll<HTMLElement>(".plaque"));
  const start = performance.now();
  let last = -1;
  let handle: number;
  function paint(now: number) {
    const step = Math.max(0, Math.floor(((now - start) * steps) / turnMs));
    if (step >= steps) {
      finish();
      return;
    }
    if (step !== last && canvas) {
      const t = step / steps;
      drawTurn(canvas, images, signs, from + direction * t * t * (3 - 2 * t));
      last = step;
    }
    handle = requestAnimationFrame(paint);
  }
  paint(start);
  return () => {
    cancelAnimationFrame(handle);
    signs.forEach((sign) => sign.style.removeProperty("left"));
  };
}
