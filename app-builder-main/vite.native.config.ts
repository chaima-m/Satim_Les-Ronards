import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";
import tsconfigPaths from "vite-tsconfig-paths";

const projectRoot = fileURLToPath(new URL(".", import.meta.url));

export default defineConfig({
  root: fileURLToPath(new URL("./native", import.meta.url)),
  base: "./",
  plugins: [react(), tailwindcss(), tsconfigPaths({ root: projectRoot })],
  build: {
    outDir: fileURLToPath(new URL("./android-web", import.meta.url)),
    emptyOutDir: true,
  },
});
