import type { Job } from "../../api";

export const JOB_NAMES: Record<Job["kind"], string> = {
  checkpoint: "Run checkpoint",
  lock: "Lock submissions",
  round_one: "Play round 1",
  round_two: "Start Round 2",
  round_three: "Start Round 3",
  bracket: "Play rounds 2 and 3",
  backup: "Back up",
  clear_lock: "Clear the lock",
  submit: "Check upload",
  practice: "Practice",
  ruling: "Settle a match",
};

/** Shows when something happened, in the organiser's own time zone. */
export function When({ iso }: { iso: string }) {
  const when = new Date(iso);
  const text = Number.isNaN(when.getTime())
    ? iso
    : when.toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
  return <time dateTime={iso}>{text}</time>;
}

export function duration(seconds: number): string {
  if (seconds < 60) return "a minute";
  const minutes = Math.ceil(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}
