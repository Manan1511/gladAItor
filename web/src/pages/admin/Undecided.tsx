import { useState } from "preact/hooks";
import { api, type UndecidedMatch, type Verdict } from "../../api";
import { Button, ConfirmDialog, Notice, Panel, seriesTitle } from "../../ui";
import { useAction } from "./action";

interface Choice {
  verdict: Verdict;
  title: string;
  /** What happens, asked before it does. */
  text: string;
}

/** Tournament matches that did not finish. No win counts before an organiser agrees. */
export function Undecided(props: { matches: UndecidedMatch[]; reload: () => void }) {
  const { problem, run } = useAction(props.reload);
  const [asking, setAsking] = useState<{ match: UndecidedMatch; choice: Choice } | null>(null);
  const close = () => {
    setAsking(null);
  };
  if (props.matches.length === 0) return null;
  return (
    <Panel title="Needs your decision">
      <p>
        These matches could not be played to the end. Until you decide, no win is announced and the
        tournament waits.
      </p>
      {problem !== null && <Notice tone="error">{problem}</Notice>}
      <ul class="admin-queue admin-decisions">
        {props.matches.map((match) => (
          <li key={match.id}>
            <div>
              <h3>
                {match.series === null ? "Round 1" : seriesTitle(match.series)}: {match.A} against{" "}
                {match.B}
              </h3>
              <p>{whatHappened(match)}</p>
              {match.failures.map((failure, index) => (
                <small key={index}>
                  {failure.side === null ? "" : `${match[failure.side]}: `}
                  {failure.message ?? failure.kind}
                </small>
              ))}
            </div>
            {match.refusal === null ? (
              <div class="admin-row">
                {choices(match).map((choice, index) => (
                  <Button
                    key={choice.verdict}
                    kind={index === 0 ? "main" : "normal"}
                    onClick={() => {
                      setAsking({ match, choice });
                    }}
                  >
                    {choice.title}
                  </Button>
                ))}
              </div>
            ) : (
              <span>{match.refusal}</span>
            )}
          </li>
        ))}
      </ul>
      {asking && (
        <ConfirmDialog
          title={`${asking.choice.title}?`}
          confirm={asking.choice.title}
          onConfirm={() => {
            const { match, choice } = asking;
            close();
            run(() => api.rule(match.id, choice.verdict));
          }}
          onClose={close}
        >
          <p>{asking.choice.text}</p>
        </ConfirmDialog>
      )}
    </Panel>
  );
}

function whatHappened(match: UndecidedMatch): string {
  if (!match.awarded) return "The match broke off, and neither bot can be given the win.";
  const loser = match.awarded === "A" ? match.B : match.A;
  return `${loser}'s bot did not start, so ${match[match.awarded]} would win.`;
}

function choices(match: UndecidedMatch): Choice[] {
  const win: Choice[] = match.awarded
    ? [
        {
          verdict: "win",
          title: `${match[match.awarded]} wins`,
          text: "The win counts like any other. You cannot change this later.",
        },
      ]
    : [];
  return [
    ...win,
    {
      verdict: "again",
      title: "Play it again",
      text: "The match machine plays this match once more. If a bot does not start again, you are asked again.",
    },
    {
      verdict: "nobody",
      title: "No points",
      text:
        match.series === null
          ? "Neither team gets points for this match. You cannot change this later."
          : "This game counts for neither team, and the series goes on. You cannot change this later.",
    },
  ];
}
