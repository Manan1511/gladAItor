import "../styles/base.css";
import { render, type ComponentType } from "preact";

/** Draw a page. Every page's `main.tsx` calls this once. */
export function start(Page: ComponentType): void {
  const app = document.getElementById("app");
  if (!app) throw new Error("no #app on this page");
  render(<Page />, app);
}
