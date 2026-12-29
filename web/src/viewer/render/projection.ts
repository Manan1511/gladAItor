import geometry from "../../../art/geometry.json";
export type Point = [number, number];
const { floor, plate } = geometry;
export const [width, height] = plate as Point;
const [tl, tr, br, bl] = [floor.topLeft, floor.topRight, floor.bottomRight, floor.bottomLeft] as [
  Point,
  Point,
  Point,
  Point,
];
// Same unit-square homography as scripts/build_sprites.py.
const dx1 = tr[0] - br[0],
  dx2 = bl[0] - br[0],
  dx3 = tl[0] - tr[0] + br[0] - bl[0];
const dy1 = tr[1] - br[1],
  dy2 = bl[1] - br[1],
  dy3 = tl[1] - tr[1] + br[1] - bl[1];
const det = dx1 * dy2 - dx2 * dy1;
const g = (dx3 * dy2 - dx2 * dy3) / det,
  h = (dx1 * dy3 - dx3 * dy1) / det;
export function project(u: number, v: number): Point {
  const w = g * u + h * v + 1;
  const axis = (i: 0 | 1) => (tl[i] * (1 - u - v) + tr[i] * (1 + g) * u + bl[i] * (1 + h) * v) / w;
  return [axis(0), axis(1)];
}
