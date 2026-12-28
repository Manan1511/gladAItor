import { useState } from "preact/hooks";
import { ApiError, type Session } from "../api";
import { Button, Field, Notice, Panel } from "../ui";

/** The organisers' password, for `/admin` and for setting up a TV. */
export function PasswordForm(props: {
  title: string;
  note: string;
  signIn: (password: string) => Promise<Session>;
}) {
  const [password, setPassword] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit() {
    setBusy(true);
    try {
      await props.signIn(password);
      location.reload(); // live updates are tied to who asked for them
    } catch (error) {
      setProblem(error instanceof ApiError ? error.message : "Something went wrong.");
      setBusy(false);
    }
  }

  return (
    <Panel title={props.title}>
      <form
        class="stack"
        onSubmit={(event) => {
          event.preventDefault();
          if (!busy) void submit();
        }}
      >
        <p>{props.note}</p>
        <Field
          label="Organisers' password"
          type="password"
          value={password}
          onInput={setPassword}
          autocomplete="current-password"
        />
        {problem !== null && <Notice tone="error">{problem}</Notice>}
        <Button type="submit" kind="main">
          Sign in
        </Button>
      </form>
    </Panel>
  );
}
