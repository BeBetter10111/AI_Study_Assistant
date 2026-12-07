import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: true,
    port: 5173,
    // Docker on Windows/macOS does not forward file-change events from a bind mount, so without polling Vite keeps
    // serving the old modules after an edit (even on a full page reload).
    watch: { usePolling: true, interval: 300 },
  },
});
