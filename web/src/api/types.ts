/** What the server answers. Keep in step with `arena.py` and `reveal.py` in `server/`. */

export type Side = "A" | "B";
export type Weapon = "gladius" | "spear" | "axe";
export type Shield = "parma" | "scutum";
export interface Loadout {
  weapon: Weapon;
  shield?: Shield | null;
}

export interface Session {
  role: "public" | "team" | "screen" | "admin";
  team: string | null;
}

export interface MatchResult {
  winner: Side | null;
  reason:
    | "knockout"
    | "double_knockout"
    | "timeout_hp"
    | "tiebreak_damage"
    | "tie"
    | "forfeit"
    | "double_forfeit";
  /** The turn it ended on. */
  turn: number;
  hp: [number, number];
  detail?: string;
}

/** How often a bot went wrong in one match. */
export interface BotHealth {
  timeout: number;
  crash: number;
  invalid: number;
  illegal: number;
}

export interface Match {
  id: string;
  A: string;
  B: string;
  /** Null when the match never finished. */
  weapons: Record<Side, Loadout> | null;
  result: MatchResult | null;
  has_replay: boolean;
}

/** A match as one of its own teams sees it. */
export interface OwnMatch extends Match {
  my_bot: BotHealth | null;
  my_failures: { kind: string; turn: number | null }[];
}

export type RunKind = "practice" | "checkpoint" | "final" | "bracket";

/** One match on its own page. Health is there only for a team that played in it. */
export interface MatchPage extends Match, Partial<Pick<OwnMatch, "my_bot" | "my_failures">> {
  kind: RunKind;
  label: string | null;
}

export interface EloRow {
  rank: number;
  /** A team, or a house bot, whose name starts with `house:`. */
  name: string;
  elo: number;
  games: number;
}

export interface StandingRow {
  rank: number;
  team: string;
  points: number;
  wins: number;
  losses: number;
  draws: number;
  failed: number;
  double_forfeits: number;
}

export type SeriesName = "semi-1" | "semi-2" | "final";

export interface Series {
  /** The better seed. Null in the final until the semi-final it comes from is decided. */
  high: string | null;
  low: string | null;
  /** Counts revealed games only. */
  wins: Record<string, number>;
  winner: string | null;
  /** Revealed games only. A tied game is played again, so there can be more than three. */
  games: Match[];
}

export interface Standings {
  elo: EloRow[];
  checkpoint: { label: string; finished: string; standings: StandingRow[] } | null;
  /** Null until the first reveal. `standings` holds revealed places only. */
  final: { complete: boolean; standings: StandingRow[] } | null;
  /** Null until every place in the final is revealed. */
  bracket: { series: Record<SeriesName, Series>; champion: string | null } | null;
  submissions_closed: boolean;
}

export type JobState = "waiting" | "running" | "done" | "failed" | "cancelled";

export interface UploadStep {
  state: JobState;
  /** Jobs in front of this one while it waits. */
  ahead: number | null;
  done: number;
  total: number | null;
}

export interface Upload {
  id: string;
  received: string;
  sha256: string;
  size: number;
  status: "received" | "accepted" | "rejected";
  /** Why it was rejected. Written by the runner, partly from the bot's own text. */
  reason: string;
  version: number | null;
  weapon: string | null;
}

export interface TeamPage {
  team: string;
  disqualified: boolean;
  submissions_closed: boolean;
  match_machine_connected: boolean;
  /** Newest first. */
  uploads: (Upload & { steps: { submit?: UploadStep; practice?: UploadStep } })[];
  /** Newest first. */
  matches: (OwnMatch & { kind: RunKind; finished: string })[];
}

export interface Team {
  name: string;
  code: string;
  disqualified: boolean;
}

export type ControlKind = "checkpoint" | "lock" | "final" | "bracket" | "backup" | "clear_lock";

export interface Job {
  id: string;
  kind: ControlKind | "submit" | "practice";
  created: string;
  state: JobState;
  team: string | null;
  upload: string | null;
  label: string | null;
  started: string | null;
  finished: string | null;
  error: string;
  done: number;
  total: number | null;
}

export interface AdminPage {
  teams: Team[];
  uploads: (Upload & { team: string })[];
  /** Newest first. */
  jobs: Job[];
  /** IDs of waiting jobs in the order they will run. */
  queue: string[];
  /** A guess for the running job, once some of its matches are done. */
  seconds_left: number | null;
  /** Why each control cannot be used now, or null if it can. */
  controls: Record<ControlKind, string | null>;
  steps: string[];
  reveal: {
    /** Steps shown so far. */
    done: number;
    total: number;
    /** What the next step does, in words. Null if there is nothing to reveal yet or any more. */
    next: string | null;
  };
  submissions_closed: boolean;
  host: { connected: boolean; problem: string | null; last_backup: string | null };
  runs: {
    job: string;
    kind: RunKind;
    label: string | null;
    team: string | null;
    upload: string | null;
    finished: string;
    games: number;
    standings: StandingRow[] | null;
    /** The whole bracket, winners included, revealed or not. */
    bracket: {
      champion: string;
      series: Record<SeriesName, Omit<Series, "games">>;
    } | null;
  }[];
}

export type Scene = "idle" | "intro" | "match" | "result" | "standings" | "bracket" | "champion";

export interface StageMatch extends Match {
  kind: RunKind;
  series: SeriesName | null;
}

/** What the screens in the hall show, at the moment the server answered. */
export interface Stage {
  scene: Scene;
  /** The match on stage, or the public one an idle stage loops. */
  match: StageMatch | null;
  turns: number;
  /** Turns played so far, with a fraction. */
  turn: number;
  /** How long the whole match scene lasts at 1x speed. */
  match_seconds: number;
  playing: boolean;
  speed: number;
  /** Seconds until the scene changes by itself. */
  ends_in: number | null;
  /** The match to load ahead of time. */
  next: StageMatch | null;
  /** Organisers only. */
  playlist?: StageMatch[];
}

export type StageOrder =
  | { action: "play" | "add" | "remove"; match: string }
  | { action: "pause" | "resume" | "restart" | "skip" }
  | { action: "speed"; speed: number }
  /** Leaves the match on stage without making it public. */
  | { action: "show"; scene: "idle" | "standings" | "bracket" | "champion" }
  /** `step` is `reveal.done + 1`, so pressing twice reveals one thing. */
  | { action: "reveal"; step: number };

/** Every match, unrevealed ones included. */
export interface AdminMatch extends Match {
  kind: RunKind;
  label: string | null;
  job: string;
  series: SeriesName | null;
  stats: Record<Side, BotHealth> | null;
  failures: { side: Side | null; kind: string; turn?: number | null; message?: string }[];
}
