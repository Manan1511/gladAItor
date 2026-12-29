import { defineConfig } from "vitest/config";

export default defineConfig({
  appType: "mpa",
  publicDir: "../public",
  build: {
    // The server's security policy refuses data: URLs, so never inline small files.
    assetsInlineLimit: 0,
    rolldownOptions: {
      // dev.html is left out on purpose: it is the viewer's test page.
      input: ["index.html", "standings.html", "match.html", "admin.html", "tv.html"],
    },
  },
  server: {
    // The long form keeps the Host header. The server refuses changes when it does not
    // match Origin, and the short form would rewrite it.
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } },
  },
  test: { environment: "happy-dom" },
});
