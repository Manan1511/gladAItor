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
  /** The side that wins a tournament match without a fight, because the other bot did not start.
   * Public only once an organiser has confirmed it. */
  awarded: Side | null;
  has_replay: boolean;
}

/** A match as one of its own teams sees it. */
export interface OwnMatch extends Match {
  my_bot: BotHealth | null;
  my_failures: { kind: string; turn: number | null }[];
}

/** `round_one` is the round robin. `bracket` holds rounds two (knockouts) and three (playoffs). */
export type RunKind = "practice" | "checkpoint" | "round_one" | "bracket";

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
  /** Health left at the end of its matches, in total. Settles who is ahead on equal points. */
  health: number;
  wins: number;
  losses: number;
  draws: number;
  failed: number;
  double_forfeits: number;
}

export type RoundNumber = 1 | 2 | 3;
export type BracketRound = "last-16" | "quarter" | "semi" | "final";

export interface Series {
  /** `quarter-1`, `semi-2`, or just `final`. */
  id: string;
  round: BracketRound;
  /** As drawn: there are no seeds. Null until the series a team comes from is decided. */
  teams: [string | null, string | null];
  /** Counts revealed games only. */
  wins: Record<string, number>;
  winner: string | null;
  /** `walkover`: the other team was disqualified. `round_one`: level after every extra game,
   * so the better round-one result went through. Null until the series is decided. */
  decided_by: "wins" | "round_one" | "walkover" | null;
  /** Revealed games only. A tied game is played again, so there can be more than three. */
  games: Match[];
}

export interface Bracket {
  /** Round by round. In each round, neighbours play each other next. */
  series: Series[];
  champion: string | null;
}

export interface Standings {
  elo: EloRow[];
  checkpoint: { label: string; finished: string; standings: StandingRow[] } | null;
  /** Null until round one has been played. The table counts only the `played` matches that
   * have been shown, so everyone starts level. */
  round_one: { played: number; total: number; standings: StandingRow[] } | null;
  /** Null until the draw has been shown. */
  bracket: Bracket | null;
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

export type ControlKind =
  "lock" | "round_one" | "round_two" | "round_three" | "bracket" | "backup" | "clear_lock";

export interface Job {
  id: string;
  kind: ControlKind | "submit" | "practice" | "checkpoint" | "ruling";
  created: string;
  state: JobState;
  team: string | null;
  upload: string | null;
  label: string | null;
  /** Teams that were disqualified when a tournament round started. */
  exclude: string[];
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
  /** Tournament matches that did not finish. Nothing is shown until each one is decided. */
  undecided: UndecidedMatch[];
  reveal: {
    /** Steps shown so far. */
    done: number;
    total: number;
    /** The round the next step belongs to. */
    round: RoundNumber | null;
    /** What the next step shows: a pair, or "the draw". */
    next: string | null;
    /** Why nothing can be revealed now, or null if it can. */
    refusal: string | null;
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
      series: Omit<Series, "games">[];
    } | null;
  }[];
}

export type Scene = "idle" | "intro" | "match" | "result" | "standings" | "bracket" | "champion";

export interface StageMatch extends Match {
  kind: RunKind;
  series: string | null;
  /** Its place in the order of round one. */
  number: number | null;
}

/** What the screens in the hall show, at the moment the server answered. */
export interface Stage {
  live?: boolean;
  waiting_for_ruling?: boolean;
  ruling?: { offered: Side | null; failures: { kind: string; phase: string; side: Side | null }[] };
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
  /** This device is not one the organisers signed in. It gets a match turn by turn while it is
   * played, without its result, and `next` is always null. */
  streamed: boolean;
  /** Organisers only. */
  playlist?: StageMatch[];
  /** Organisers only: the round plays on by itself, match after match. */
  auto?: boolean;
  /** Organisers only: what is left to watch of the round, at the current speed. */
  round?: { number: RoundNumber; matches: number; seconds: number } | null;
}

/** The turns of the match on stage that have been played. */
export interface StageTurns {
  /** The replay without its turns and result. Only in the first answer. */
  start?: { loadouts: Record<Side, Loadout> };
  turns: unknown[];
}

export type StageOrder =
  | { action: "play" | "add" | "remove"; match: string }
  | { action: "pause" | "resume" | "restart" | "skip" }
  | { action: "speed"; speed: number }
  /** Leaves the match on stage without making it public. */
  | { action: "show"; scene: "idle" | "standings" | "bracket" | "champion" }
  /** `step` is `reveal.done + 1`, so pressing twice reveals one thing. */
  | { action: "reveal"; step: number; auto?: boolean }
  /** The match on stage still ends; then the stage waits. */
  | { action: "stop_auto" };

/** Every match, unrevealed ones included. */
export interface AdminMatch extends Match {
  kind: RunKind;
  label: string | null;
  job: string;
  series: string | null;
  stats: Record<Side, BotHealth> | null;
  failures: { side: Side | null; kind: string; turn?: number | null; message?: string }[];
}

/** `win` confirms the win of the only bot that started. `again` plays the match once more.
 * `nobody` gives no points; a bracket series then goes on with another game. */
export type Verdict = "win" | "again" | "nobody";

export interface UndecidedMatch extends AdminMatch {
  /** Why it cannot be decided now, or null if it can. */
  refusal: string | null;
}
