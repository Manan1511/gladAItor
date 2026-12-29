/** The stage server uses this same interval. Animation time is measured in replay milliseconds. */
export const BEAT_MS = 600;

interface Display {
  paint(turn: number, elapsed: number): void;
  playing(value: boolean): void;
  emit(event: "turn" | "end", turn: number, total: number): void;
}

/**
 * Timers commit turns even when the browser throttles animation frames. Frames only
 * sample the current turn, so a slow renderer never changes the stage clock.
 */
export class Playback {
  private turn = 0;
  private total = 0;
  private loaded = 0;
  private playing = false;
  private speed = 1;
  private offset = 0;
  private started = 0;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private frame: number | undefined;

  constructor(
    private readonly display: Display,
    private readonly loop: boolean,
  ) {}

  load(total: number, loaded: number) {
    this.pause();
    this.turn = 0;
    this.offset = 0;
    this.total = total;
    this.loaded = loaded;
    this.display.paint(0, 0);
    if (this.loop) this.play();
  }

  append(loaded: number) {
    this.loaded = loaded;
    if (this.playing && this.timer === undefined) this.schedule();
  }

  private elapsed() {
    return this.offset + (performance.now() - this.started) * this.speed;
  }

  private readonly animate = () => {
    const elapsed = this.elapsed();
    if (elapsed < BEAT_MS) this.display.paint(this.turn, elapsed);
    this.frame = requestAnimationFrame(this.animate);
  };

  private schedule() {
    // A live stream may be playing but waiting. Time spent waiting never advances it.
    if (!this.playing || (this.turn === this.loaded && this.loaded < this.total)) return;
    this.started = performance.now();
    const delay = Math.max(0, Math.ceil((BEAT_MS - this.offset) / this.speed));
    this.timer = setTimeout(this.commit, delay);
    if (this.turn < this.total) this.frame = requestAnimationFrame(this.animate);
  }

  private stop() {
    if (this.timer !== undefined) {
      this.offset = this.elapsed();
      clearTimeout(this.timer);
      this.timer = undefined;
    }
    if (this.frame !== undefined) cancelAnimationFrame(this.frame);
    this.frame = undefined;
  }

  private readonly commit = () => {
    this.stop();
    // Carry late timer delivery forward instead of accumulating drift.
    this.offset = Math.max(0, this.offset - BEAT_MS);
    // A thumbnail holds the last pose for one beat before returning to the opening.
    this.turn = this.turn === this.total ? 0 : this.turn + 1;
    if (this.turn === this.loaded) this.offset = 0;
    if (this.turn === this.total && !this.loop) {
      this.pause();
      this.display.paint(this.turn, 0);
      this.display.emit("turn", this.turn, this.total);
      this.display.emit("end", this.turn, this.total);
      return;
    }
    this.schedule();
    this.display.paint(this.turn, 0);
    this.display.emit("turn", this.turn, this.total);
  };

  play() {
    if (this.playing || !this.total || (!this.loop && this.turn === this.total)) return;
    this.playing = true;
    this.display.playing(true);
    this.schedule();
  }

  pause() {
    this.stop();
    this.playing = false;
    this.display.playing(false);
  }

  toggle() {
    if (this.playing) this.pause();
    else {
      if (this.turn === this.total) this.seek(0);
      this.play();
    }
  }

  seek(to: number) {
    if (Number.isNaN(to)) return;
    this.stop();
    this.turn = Math.min(Math.max(Math.trunc(to), 0), this.loaded);
    this.offset = 0;
    if (!this.loop && this.turn === this.total) this.pause();
    this.display.paint(this.turn, 0);
    this.schedule();
    this.display.emit("turn", this.turn, this.total);
  }

  setSpeed(speed: number) {
    if (!Number.isFinite(speed) || speed <= 0) throw new RangeError("speed must be above zero");
    this.stop();
    this.speed = speed;
    this.schedule();
  }
}
