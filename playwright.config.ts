import { defineConfig } from "./web/node_modules/@playwright/test";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

function findChromium(): string | undefined {
  const base = path.join(os.homedir(), ".cache", "ms-playwright");
  if (!fs.existsSync(base)) return undefined;
  const dirs = fs.readdirSync(base).filter((d) => d.startsWith("chromium-")).sort().reverse();
  for (const d of dirs) {
    const candidate = path.join(base, d, "chrome-linux64", "chrome");
    if (fs.existsSync(candidate)) return candidate;
    const candidateArm = path.join(base, d, "chrome-linux", "chrome");
    if (fs.existsSync(candidateArm)) return candidateArm;
  }
  return undefined;
}

const executablePath = findChromium();

export default defineConfig({
  testDir: "./tests/e2e",
  timeout: 30000,
  use: {
    baseURL: "http://127.0.0.1:8765",
    headless: true,
    launchOptions: executablePath ? { executablePath } : undefined,
  },
  webServer: {
    command: ".venv/bin/uvicorn backend.api.main:app --host 127.0.0.1 --port 8765",
    url: "http://127.0.0.1:8765/api/health",
    reuseExistingServer: false,
    timeout: 20000,
  },
});
