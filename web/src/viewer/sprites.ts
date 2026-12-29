/** Coordinates in the packed, native-resolution gladiator atlases. */
export interface SpriteLayout {
  anchor: [number, number];
  width: number;
  columns: number;
  rows: string[];
  directions: Record<"right" | "up" | "down", { y: number; height: number }>;
}

export type Facing = keyof SpriteLayout["directions"] | "left";

export async function loadGladiator(team: string, weapon: string, shield: string) {
  const name = weapon === "Axe" ? weapon : `${weapon}-${shield}`;
  const image = new Image();
  image.src = `/atlas/${team}-${name}.png`;
  const [response] = await Promise.all([
    fetch(`/atlas/gladiator-${weapon.toLowerCase()}.json`),
    image.decode(),
  ]);
  if (!response.ok) throw new Error("Missing sprite metadata");
  const layout = (await response.json()) as SpriteLayout;
  return { image, layout };
}

export type Gladiator = Awaited<ReturnType<typeof loadGladiator>>;

/** All indices here are zero-based. A knockout is a pose, not a loop. */
export function clip(layout: SpriteLayout, animation: string) {
  const pose = animation === "knockout";
  const source = pose ? "knockback" : animation === "victory" ? "idle" : animation;
  const row = layout.rows.indexOf(source);
  if (row < 0) throw new Error(`Unknown animation: ${animation}`);
  return { row, start: pose ? 5 : 0, length: pose ? 1 : layout.columns };
}

export function drawGladiator(
  ctx: CanvasRenderingContext2D,
  sprite: Gladiator,
  facing: Facing,
  row: number,
  column: number,
  x: number,
  y: number,
  scale = 1,
) {
  const { image, layout } = sprite;
  const { width, anchor } = layout;
  const mirror = facing === "left";
  const strip = layout.directions[facing === "left" ? "right" : facing];
  ctx.save();
  ctx.imageSmoothingEnabled = false;
  ctx.translate(Math.round(x), Math.round(y));
  ctx.scale(mirror ? -scale : scale, scale);
  ctx.drawImage(
    image,
    column * width,
    strip.y + row * strip.height,
    width,
    strip.height,
    -anchor[0],
    -anchor[1],
    width,
    strip.height,
  );
  ctx.restore();
}
