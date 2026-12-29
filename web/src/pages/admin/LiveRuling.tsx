import { useState } from "preact/hooks";
import { api, useLive, type Verdict } from "../../api";
import { Button, ConfirmDialog, Notice, Panel } from "../../ui";
import { useAction } from "./action";

export function LiveRuling() {
  const { data, reload } = useLive(api.stage);
  const { problem, run } = useAction(reload);
  const [choice, setChoice] = useState<{ match: string; verdict: Verdict; label: string } | null>(
    null,
  );
  const match = data?.match;
  const ruling = data?.ruling;
  if (!match || !ruling) return null;
  const options: { verdict: Verdict; label: string }[] = [
    { verdict: "again", label: "Play it again" },
    { verdict: "nobody", label: "No points" },
  ];
  if (ruling.offered) options.unshift({ verdict: "win", label: `${match[ruling.offered]} wins` });
  return (
    <Panel title="Live fight needs your decision">
      <p>
        {match.A} vs {match.B}
      </p>
      <ul>
        {ruling.failures.map((failure, i) => (
          <li key={i}>
            {failure.side ? match[failure.side] : "Match machine"} · {failure.phase} ·{" "}
            {failure.kind}
          </li>
        ))}
      </ul>
      {problem && <Notice tone="error">{problem}</Notice>}
      <div class="pair">
        {options.map(({ verdict, label }) => (
          <Button
            key={verdict}
            onClick={() => {
              setChoice({ match: match.id, verdict, label });
            }}
          >
            {label}
          </Button>
        ))}
      </div>
      {choice?.match === match.id && (
        <ConfirmDialog
          title="Confirm live ruling"
          confirm={choice.label}
          onClose={() => {
            setChoice(null);
          }}
          onConfirm={() => {
            setChoice(null);
            run(() => api.ruleLive(choice.match, choice.verdict));
          }}
        >
          <p>The show will continue after this decision.</p>
        </ConfirmDialog>
      )}
    </Panel>
  );
}
