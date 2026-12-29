import type { Session } from "../../api";

const KEY = "gladaitor.entrance";
const LIFETIME_MS = 60_000;

/** Carries animation intent across a reload. The session still comes from the server. */
export function rememberEntrance(session: Session) {
  if (session.role !== "team" || !session.team) return;
  try {
    sessionStorage.setItem(KEY, JSON.stringify([session.team, Date.now()]));
  } catch {
    // The team can enter immediately when storage is unavailable.
  }
}

export function takeEntrance(session: Session): boolean {
  try {
    const saved = sessionStorage.getItem(KEY);
    sessionStorage.removeItem(KEY);
    if (saved === null || session.role !== "team" || !session.team) return false;
    const marker: unknown = JSON.parse(saved);
    if (!Array.isArray(marker) || marker[0] !== session.team || typeof marker[1] !== "number") {
      return false;
    }
    const age = Date.now() - marker[1];
    return age >= 0 && age < LIFETIME_MS;
  } catch {
    return false;
  }
}
