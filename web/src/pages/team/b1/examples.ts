import type { StandingRow, EloRow, Standings, BotHealth } from "../../../api";

export const practice: EloRow[] = [
  { rank: 1, name: "Iron Laurel", elo: 1648, games: 32 },
  { rank: 2, name: "Crimson Cohort", elo: 1610, games: 32 },
  { rank: 3, name: "Blue Phalanx", elo: 1582, games: 30 },
  { rank: 4, name: "Marble Legion", elo: 1549, games: 28 },
  { rank: 5, name: "Vesta", elo: 1511, games: 27 },
];
export const checkpoint: StandingRow[] = [
  {
    rank: 1,
    team: "Iron Laurel",
    points: 7,
    health: 310,
    wins: 6,
    draws: 2,
    losses: 0,
    failed: 0,
    double_forfeits: 0,
  },
  {
    rank: 2,
    team: "Crimson Cohort",
    points: 5,
    health: 280,
    wins: 4,
    draws: 2,
    losses: 2,
    failed: 0,
    double_forfeits: 0,
  },
  {
    rank: 3,
    team: "Blue Phalanx",
    points: 4,
    health: 190,
    wins: 4,
    draws: 0,
    losses: 4,
    failed: 0,
    double_forfeits: 0,
  },
  {
    rank: 4,
    team: "Marble Legion",
    points: 3,
    health: 150,
    wins: 3,
    draws: 0,
    losses: 5,
    failed: 0,
    double_forfeits: 0,
  },
  {
    rank: 5,
    team: "Vesta",
    points: 1,
    health: 40,
    wins: 1,
    draws: 0,
    losses: 7,
    failed: 0,
    double_forfeits: 0,
  },
];
export const roundOneRows: StandingRow[] = [
  {
    rank: 1,
    team: "Blue Phalanx",
    points: 32,
    health: 1510,
    wins: 30,
    draws: 4,
    losses: 6,
    failed: 0,
    double_forfeits: 0,
  },
  {
    rank: 2,
    team: "Iron Laurel",
    points: 26,
    health: 1390,
    wins: 24,
    draws: 4,
    losses: 12,
    failed: 0,
    double_forfeits: 0,
  },
  {
    rank: 3,
    team: "Marble Legion",
    points: 19,
    health: 1120,
    wins: 19,
    draws: 0,
    losses: 21,
    failed: 0,
    double_forfeits: 0,
  },
  {
    rank: 4,
    team: "Vesta",
    points: 14,
    health: 860,
    wins: 14,
    draws: 0,
    losses: 26,
    failed: 0,
    double_forfeits: 0,
  },
  {
    rank: 5,
    team: "Crimson Cohort",
    points: 9,
    health: 420,
    wins: 9,
    draws: 0,
    losses: 31,
    failed: 0,
    double_forfeits: 0,
  },
];
// Independent review snapshots. Only the view after round one has a bracket.
export const releases: Record<string, Pick<Standings, "round_one" | "bracket">> = {
  waiting: { round_one: null, bracket: null },
  partial: { round_one: { played: 7, total: 10, standings: roundOneRows }, bracket: null },
  complete: {
    round_one: { played: 10, total: 10, standings: roundOneRows },
    bracket: {
      champion: null,
      series: [
        {
          id: "semi-1",
          round: "semi",
          teams: ["Blue Phalanx", "Vesta"],
          wins: { "Blue Phalanx": 1 },
          winner: null,
          decided_by: null,
          games: [
            {
              id: "S1",
              A: "Blue Phalanx",
              B: "Vesta",
              weapons: null,
              result: { turn: 65, winner: "A", reason: "knockout", hp: [12, 0] },
              awarded: null,
              has_replay: true,
            },
          ],
        },
        {
          id: "semi-2",
          round: "semi",
          teams: ["Iron Laurel", "Marble Legion"],
          wins: {},
          winner: null,
          decided_by: null,
          games: [],
        },
        {
          id: "final",
          round: "final",
          teams: [null, null],
          wins: {},
          winner: null,
          decided_by: null,
          games: [],
        },
      ],
    },
  },
};
export interface ExampleMatch {
  id: string;
  A: string;
  B: string;
  outcome: string;
  turns: number;
  health?: BotHealth;
}
export const games: Record<string, ExampleMatch[]> = {
  practice: [
    {
      id: "P-108",
      A: "Iron Laurel",
      B: "Crimson Cohort",
      outcome: "Win",
      turns: 48,
      health: { timeout: 0, crash: 0, invalid: 1, illegal: 0 },
    },
    {
      id: "P-104",
      A: "Blue Phalanx",
      B: "Iron Laurel",
      outcome: "Loss",
      turns: 63,
      health: { timeout: 1, crash: 0, invalid: 0, illegal: 2 },
    },
    {
      id: "P-101",
      A: "Iron Laurel",
      B: "Marble Legion",
      outcome: "Tie",
      turns: 200,
      health: { timeout: 0, crash: 0, invalid: 0, illegal: 0 },
    },
  ],
  checkpoint: [
    { id: "C-014", A: "Iron Laurel", B: "Vesta", outcome: "Iron Laurel won", turns: 41 },
    { id: "C-018", A: "Crimson Cohort", B: "Iron Laurel", outcome: "Tie", turns: 200 },
  ],
  round_one: [
    { id: "F-072", A: "Vesta", B: "Marble Legion", outcome: "Vesta won", turns: 76 },
    { id: "F-073", A: "Iron Laurel", B: "Blue Phalanx", outcome: "Blue Phalanx won", turns: 94 },
  ],
};
