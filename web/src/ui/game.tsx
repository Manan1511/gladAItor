/** Plain first versions. Person B restyles them; keep the props (docs/plans/webapp-split.md). */
import type { Loadout, Side } from "../api";

/** Side A is red and side B is blue, everywhere. */
export function Banner(props: { name: string; side: Side; large?: boolean }) {
  return (
    <span class={`banner banner-${props.side} ${props.large ? "banner-large" : ""}`}>
      {props.name}
    </span>
  );
}

export function WeaponIcon({ loadout }: { loadout: Loadout }) {
  const name = loadout.shield ? `${loadout.weapon} and ${loadout.shield}` : loadout.weapon;
  return <span class={`weapon weapon-${loadout.weapon}`}>{name}</span>;
}

export function Laurel({ rank }: { rank: number }) {
  return <span class={`laurel laurel-${rank}`}>{rank}</span>;
}

/** Decoration only. It must not appear when the visitor asks for reduced motion. */
export function Confetti() {
  return <span class="confetti" aria-hidden="true" />;
}
