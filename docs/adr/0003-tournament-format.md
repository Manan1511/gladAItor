# ADR 0003: Tournament format

- **Status:** accepted by @Manan1511, December 29, 2026
- **Replaces:** the final round robin (10 games per pairing) and the seeded top-4 bracket of
  the design doc

## Context

Every match that counts is shown on the big screen at normal speed, like a live match, although
it takes about a second to calculate. A match lasts about 1.4 minutes on screen with its
introduction and result. With 30 teams, everyone against everyone once would take about 10 hours.

## Decision

There are no seeds. All teams start equal.

| Round | Format | On screen, 30 teams |
| --- | --- | --- |
| 1. Round robin | Every team plays 6 random opponents once. The standings update after each match | about 2 hours |
| 2. Knockouts | The best 8 are drawn at random, best of 3, through the quarterfinals | 10 to 15 minutes |
| 3. Playoffs | Semi-finals and final, best of 3 | 10 to 15 minutes |

- **Level on points in round 1:** more health left at the end of all matches together ranks
  higher. A bot that forfeits keeps none. An exact tie is settled by a reproducible draw
  using the event seed and team names.
- **A bot that does not start** (or cannot start again after a crash) loses the match, and its
  opponent keeps full health. This never happens by itself: an organiser first confirms the win,
  has the match played again, or gives neither team points. Until every unfinished match of a
  round is decided, the next round cannot be played and the round cannot be shown. The same goes
  for a match that broke off for another reason, which counts for nobody unless it is played again.
- **Tied or aborted bracket games** are played again, up to 3 extra games per series. If the
  series is still level, the better round 1 result goes through.
- **Disqualified teams:** before the bracket is played, the next team moves up. Afterwards the
  bracket is played again: the opponent goes through, and only the series that change are
  replayed.
- Teams practise locally. The server queues upload validation in Docker, then hosts only
  tournament matches.
- With 7 teams or fewer, everyone plays everyone. With fewer than 8, the bracket uses the
  largest round that fits. Round 2 is skipped when the bracket starts with semifinals
  or the final. Otherwise, the organisers start Round 3 separately after Round 2 ends.

`EventConfig.opponents` (even) and `EventConfig.qualifiers` (2, 4, 8 or 16) change the numbers
when the event is created.

## Consequences

- Luck matters more than with thousands of matches, and the two best teams can meet early.
- Matches are still played ahead of time, in secret. The stage releases them one by one.
