import type { Side } from "../../api/types";
import { BEAT_MS } from "../player/playback";
import { toward, type Scene } from "../replay/timeline";
import type { Position } from "../replay/types";
import type { Facing } from "../sprites";

type Animation =
  "idle" | "walk" | "attack" | "lunge" | "brace" | "block" | "hurt" | "knockback" | "knockout";
type Action = "walk" | "attack" | "lunge" | "brace" | "block";
type Impact = "hit" | "block" | "brace" | "riposte" | "wall" | "fire";

export interface Pose {
  side: Side;
  pos: Position;
  facing: Facing;
  animation: Animation;
  frame: number;
  impact?: { kind: Impact; progress: number };
  trail?: Position;
}

interface Track {
  side: Side;
  from: Position;
  to: Position;
  facing: Facing;
  action?: Action;
  step?: Position;
  blockedStep?: Position;
  repelled: boolean;
  pushed: boolean;
  wall: boolean;
  counter: boolean;
  hitAt?: number;
  contactFacing?: Facing;
  fire: boolean;
  falls: boolean;
}

// All 12-frame strike sheets reach contact around column 7 (one-based).
const BRACE = 210;
const STRIKE = 300;
const PUSH = 330;
const RIPOSTE = 432;
const FIRE = 465;

function tile(value: unknown): Position | undefined {
  if (!Array.isArray(value) || value.length !== 2 || !value.every(Number.isInteger)) return;
  return [Number(value[0]), Number(value[1])];
}

/** Resolve each side's simultaneous action and reactions once, when entering the beat. */
export function planMotion(before: Scene, after: Scene) {
  const track = (index: 0 | 1): Track => {
    const fighter = after.state.gladiators[index];
    return {
      side: fighter.side,
      from: before.state.gladiators[index].pos,
      to: fighter.pos,
      facing: after.facing[fighter.side],
      repelled: false,
      pushed: false,
      wall: false,
      counter: false,
      fire: false,
      falls: fighter.hp === 0,
    };
  };
  const tracks = { A: track(0), B: track(1) };
  for (const cue of after.cues) {
    if (!("event" in cue)) {
      tracks[cue.side].action = cue.effect === "guard" ? "block" : "brace";
      continue;
    }
    const { event } = cue;
    if (!event.side) continue;
    const actor = tracks[event.side];
    const other = event.side === "A" ? tracks.B : tracks.A;
    switch (cue.effect) {
      case "walk":
      case "lunge":
        actor.action = cue.effect;
        actor.step = tile(event.dest) ?? actor.to;
        break;
      case "stumble": {
        const dest = tile(event.dest);
        if (dest) actor.blockedStep = dest;
        actor.action = "walk";
        break;
      }
      case "hit":
      case "miss":
        actor.action = event.strike === "lunge" ? "lunge" : "attack";
        if (cue.effect === "hit") other.hitAt = STRIKE;
        break;
      case "braceHit":
        actor.action = "brace";
        actor.facing = toward(actor.from, other.step ?? other.from);
        other.repelled = true;
        other.hitAt = BRACE;
        break;
      case "block":
        actor.action = "block";
        actor.hitAt = STRIKE;
        break;
      case "counter":
        actor.counter = true;
        other.hitAt = RIPOSTE;
        break;
      case "knockback":
        actor.pushed = true;
        actor.step = tile(event.origin) ?? actor.step ?? actor.from;
        break;
      case "impact":
        actor.wall = true;
        break;
      case "scorch":
        actor.fire = true;
        break;
    }
  }
  for (const actor of [tracks.A, tracks.B]) {
    const other = actor.side === "A" ? tracks.B : tracks.A;
    const weapon = after.state.gladiators[actor.side === "A" ? 0 : 1].loadout.weapon;
    // Event payloads are open-ended in the schema. Never request a missing atlas row.
    if (
      (actor.action === "brace" && weapon !== "spear") ||
      (actor.action === "block" && weapon === "axe") ||
      (actor.action === "lunge" && weapon !== "gladius")
    )
      actor.action = "attack";
    // A lunge can close a diagonal gap. Movement faces along the step,
    // then the strike faces the opponent's start tile, as in the replay.
    if (actor.action === "lunge" && actor.step && !actor.repelled)
      actor.contactFacing = toward(actor.step, other.from);
    if (actor.action === "block") actor.facing = toward(actor.from, other.step ?? other.from);
    if (actor.pushed || actor.wall) actor.hitAt ??= STRIKE;
  }
  return tracks;
}

function fraction(ms: number, start: number, end: number) {
  return Math.min(1, Math.max(0, (ms - start) / (end - start)));
}
function ease(t: number) {
  return t * t * (3 - 2 * t);
}
function between(a: Position, b: Position, t: number): Position {
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
}

// A parma can counter a spear before the push resolves.
function pushTime(track: Track) {
  return track.counter ? RIPOSTE + 30 : PUSH;
}

function position(track: Track, ms: number): Position {
  const { from, to, step, blockedStep } = track;
  const push = pushTime(track);
  if (track.pushed && ms >= push)
    return between(step ?? from, to, ease(fraction(ms, push, Math.min(push + 140, BEAT_MS - 25))));
  const end = track.repelled
    ? BRACE
    : (track.hitAt ?? (track.action === "lunge" ? STRIKE : BEAT_MS));
  if (track.repelled && ms >= BRACE)
    return between(step ?? from, to, ease(fraction(ms, BRACE, 385)));
  if (blockedStep) {
    const progress = fraction(ms, 0, Math.min(end, 300));
    return between(from, blockedStep, 0.18 * Math.sin(Math.PI * progress));
  }
  const t = fraction(ms, track.action === "lunge" ? 80 : 0, end);
  return between(from, step ?? to, ease(t));
}

export function restingPose(scene: Scene, index: 0 | 1, reduced: boolean): Pose {
  const { side, pos, hp } = scene.state.gladiators[index];
  return {
    side,
    pos,
    facing: scene.facing[side],
    animation: hp === 0 ? "knockout" : "idle",
    frame: hp === 0 || reduced ? 0 : idleFrame(scene.state.turn, 0),
  };
}

function idleFrame(turn: number, ms: number) {
  return Math.floor(((turn * BEAT_MS + ms) * 12) / 1000) % 12;
}

/** Absolute-time sampling makes seeking, pausing and skipping display frames equivalent. */
export function sampleMotion(track: Track, turn: number, ms: number, reduced = false): Pose {
  const { side, action, facing, hitAt } = track;
  const pose: Pose = {
    side,
    facing: ms >= STRIKE - 60 ? (track.contactFacing ?? facing) : facing,
    pos: position(track, ms),
    animation: "idle",
    frame: idleFrame(turn, ms),
  };
  const play = (name: Animation, t: number) => {
    pose.animation = name;
    pose.frame = Math.min(11, Math.floor(12 * t));
  };
  const shield = action === "block";
  const hit = hitAt ?? (track.fire ? FIRE : undefined);
  const push = pushTime(track);
  if (reduced) {
    pose.pos = ms < STRIKE ? track.from : track.to;
    pose.frame = 0;
    if (track.falls && ms >= (hit ?? FIRE)) pose.animation = "knockout";
    else if (action && ms >= BRACE && ms < RIPOSTE) play(action, 0.55);
    return pose;
  }
  if (action === "walk") play("walk", fraction(ms, 0, track.repelled ? BRACE : (hitAt ?? BEAT_MS)));
  if (action === "attack" || action === "lunge") {
    const contact = track.repelled ? BRACE : STRIKE;
    const phase =
      ms < contact
        ? 0.5 * fraction(ms, action === "lunge" ? 0 : 55, contact)
        : 0.5 + 0.5 * fraction(ms, contact, 535);
    play(action, phase);
    if (action === "lunge" && ms > 100 && ms < contact) pose.trail = position(track, ms - 65);
  }
  if (shield || action === "brace") {
    // Raise, hold through the strike, then lower. Riposte uses the weapon's strike row.
    if (track.counter && ms >= PUSH)
      play(
        "attack",
        ms < RIPOSTE ? 0.5 * fraction(ms, PUSH, RIPOSTE) : 0.5 + 0.5 * fraction(ms, RIPOSTE, 590),
      );
    else
      play(shield ? "block" : "brace", 0.5 * (fraction(ms, 0, 180) + fraction(ms, 410, BEAT_MS)));
  }
  if (hit !== undefined && ms >= hit) {
    let kind: Impact = "hit";
    if (hit === FIRE) kind = "fire";
    else if (hit === RIPOSTE) kind = "riposte";
    else if (hit === BRACE) kind = "brace";
    else if (shield) kind = "block";
    else if (track.wall) kind = "wall";
    if (ms - hit < 115) pose.impact = { kind, progress: (ms - hit) / 115 };
    // A simultaneous strike must reach contact before the attacker recoils.
    const recoil = hit + (hit === STRIKE && (action === "attack" || action === "lunge") ? 45 : 0);
    if (ms >= recoil && !shield && !track.pushed && !track.wall && hit !== FIRE)
      play("hurt", fraction(ms, recoil, BEAT_MS));
  }
  if ((track.pushed || track.wall) && ms >= push) play("knockback", fraction(ms, push, BEAT_MS));
  if (track.falls) {
    const fall =
      track.pushed || track.wall
        ? push
        : track.counter
          ? RIPOSTE + 30
          : Math.max(hit ?? FIRE, STRIKE + 45);
    if (ms >= fall) {
      pose.animation = "knockback";
      pose.frame = Math.floor(5 * fraction(ms, fall, Math.min(BEAT_MS - 30, fall + 150)));
      if (pose.frame === 5) {
        pose.animation = "knockout";
        pose.frame = 0;
      }
    }
  }
  return pose;
}
