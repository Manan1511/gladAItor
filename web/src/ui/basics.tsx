/** Plain first versions. Person B restyles them; keep the props (docs/plans/webapp-split.md). */
import type { ComponentChildren, JSX } from "preact";
import { useEffect, useId, useRef } from "preact/hooks";

export function Panel(props: { title?: string; children: ComponentChildren }) {
  return (
    <section class="panel">
      {props.title !== undefined && <h2>{props.title}</h2>}
      {props.children}
    </section>
  );
}

export interface ButtonProps {
  children: ComponentChildren;
  onClick?: () => void;
  type?: "button" | "submit";
  /** danger: for something that cannot be undone. */
  kind?: "normal" | "main" | "danger";
  /** Why it cannot be pressed now. Shown beside the button, not only as a tooltip. */
  blocked?: string | null;
}

export function Button({
  children,
  onClick,
  type = "button",
  kind = "normal",
  blocked,
}: ButtonProps) {
  const why = useId();
  const off = blocked != null;
  return (
    <span class="button-with-reason">
      <button
        type={type}
        class={`button button-${kind}`}
        disabled={off}
        aria-describedby={off ? why : undefined}
        onClick={() => onClick?.()}
      >
        {children}
      </button>
      {off && <small id={why}>{blocked}</small>}
    </span>
  );
}

export interface FieldProps {
  label: string;
  value: string;
  onInput: (value: string) => void;
  type?: "text" | "password";
  error?: string | null;
  autocomplete?: string;
}

export function Field({ label, value, onInput, type = "text", error, autocomplete }: FieldProps) {
  const id = useId();
  return (
    <p class="field">
      <label for={id}>{label}</label>
      <input
        id={id}
        {...(type === "password" ? { type: "password" } : { type: "text" })}
        value={value}
        autocomplete={autocomplete}
        aria-invalid={error != null}
        aria-describedby={error != null ? `${id}-error` : undefined}
        onInput={(event) => {
          onInput(event.currentTarget.value);
        }}
      />
      {error != null && <span id={`${id}-error`}>{error}</span>}
    </p>
  );
}

export interface Column<Row> {
  title: string;
  /** What a phone shows instead of the title. */
  short?: string;
  cell: (row: Row) => ComponentChildren;
  /** Line numbers up on the right. */
  number?: boolean;
}

export function Table<Row>(props: {
  caption: string;
  columns: Column<Row>[];
  rows: Row[];
  rowKey: (row: Row) => string;
  large?: boolean;
}) {
  const style = (column: Column<Row>) => (column.number ? "number" : undefined);
  return (
    <div class="table-wrap" role="region" aria-label={props.caption} tabIndex={0}>
      <table class={props.large ? "table table-large" : "table"}>
        <caption>{props.caption}</caption>
        <thead>
          <tr>
            {props.columns.map((column) => (
              <th key={column.title} scope="col" class={style(column)} data-short={column.short}>
                {column.title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {props.rows.map((row) => (
            <tr key={props.rowKey(row)}>
              {props.columns.map((column) => (
                <td key={column.title} class={style(column)} data-title={column.title}>
                  {column.cell(row)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Mount it to open it. The browser traps focus and closes it on Escape. */
export function Dialog(props: { title: string; onClose: () => void; children: ComponentChildren }) {
  const ref = useRef<HTMLDialogElement>(null);
  const title = useId();
  useEffect(() => {
    const dialog = ref.current;
    const opener = document.activeElement;
    if (!dialog) return;
    dialog.showModal();
    return () => {
      if (dialog.open) dialog.close();
      if (
        opener instanceof HTMLElement &&
        opener.isConnected &&
        document.activeElement === document.body
      ) {
        opener.focus({ preventScroll: true });
      }
    };
  }, []);
  return (
    <dialog ref={ref} class="dialog" aria-labelledby={title} onClose={props.onClose}>
      <h2 id={title}>{props.title}</h2>
      <button
        type="button"
        class="button button-main close"
        aria-label="Close panel"
        onClick={() => ref.current?.close()}
      >
        ×
      </button>
      <div class="panel-body">{props.children}</div>
    </dialog>
  );
}

export function ConfirmDialog(props: {
  title: string;
  /** The word on the button that goes ahead, such as "Lock submissions". */
  confirm: string;
  onConfirm: () => void;
  onClose: () => void;
  children: ComponentChildren;
}) {
  return (
    <Dialog title={props.title} onClose={props.onClose}>
      {props.children}
      <div class="dialog-actions">
        <Button onClick={props.onClose}>Cancel</Button>
        <Button kind="danger" onClick={props.onConfirm}>
          {props.confirm}
        </Button>
      </div>
    </Dialog>
  );
}

export function Tabs<Name extends string>(props: {
  label: string;
  tabs: { name: Name; title: string }[];
  current: Name;
  onChange: (name: Name) => void;
}) {
  return (
    <nav class="tabs" aria-label={props.label}>
      {props.tabs.map((tab) => (
        <button
          key={tab.name}
          type="button"
          aria-pressed={tab.name === props.current}
          onClick={() => {
            props.onChange(tab.name);
          }}
        >
          {tab.title}
        </button>
      ))}
    </nav>
  );
}

export type Tone = "good" | "bad" | "busy" | "waiting";
const MARKS: Record<Tone, string> = { good: "✓", bad: "✗", busy: "▶", waiting: "…" };

/** Always a mark and a word, so it never depends on colour. */
export function Status(props: { tone: Tone; children: ComponentChildren }) {
  return (
    <span class={`status status-${props.tone}`}>
      <span aria-hidden="true">{MARKS[props.tone]}</span> {props.children}
    </span>
  );
}

/** Leave `total` null when it is not known yet. */
export function Progress(props: { label: string; done: number; total: number | null }) {
  const known: JSX.IntrinsicElements["progress"] =
    props.total !== null ? { value: props.done, max: Math.max(props.total, 1) } : {};
  return (
    <label class="progress">
      {props.label} <progress {...known} />{" "}
      {props.total !== null && `${props.done} of ${props.total}`}
    </label>
  );
}

export function Notice(props: { tone: "info" | "error"; children: ComponentChildren }) {
  return (
    <div class={`notice notice-${props.tone}`} role={props.tone === "error" ? "alert" : "status"}>
      {props.children}
    </div>
  );
}

export function Loading(props: { children?: ComponentChildren }) {
  return (
    <p class="loading" role="status">
      {props.children ?? "Loading…"}
    </p>
  );
}

export function Empty(props: { children: ComponentChildren }) {
  return <p class="empty">{props.children}</p>;
}
