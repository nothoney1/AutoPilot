import fs from 'node:fs'
import path from 'node:path'
import { defineConfig } from '@playwright/test'

// Edge installs a new versioned folder on every update, so resolve the newest
// EdgeCore build instead of pinning one version (a stale pin silently leaves
// Playwright without a browser and every test fails to launch).
function newestEdgeCore() {
  const root = 'C:\\Program Files (x86)\\Microsoft\\EdgeCore'
  try {
    return fs
      .readdirSync(root)
      .map((version) => ({ version, exe: path.join(root, version, 'msedge.exe') }))
      .filter((entry) => fs.existsSync(entry.exe))
      .sort((a, b) => b.version.localeCompare(a.version, undefined, { numeric: true }))
      .map((entry) => entry.exe)[0]
  } catch {
    return undefined
  }
}

const candidates = [
  newestEdgeCore(),
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
].filter(Boolean)
const foundExe = candidates.find((p) => fs.existsSync(p))

export default defineConfig({
  testDir: './tests/e2e',
  timeout: 90000,
  expect: { timeout: 10000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [['list']],
  use: {
    baseURL: process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:8000',
    headless: true,
    viewport: { width: 1366, height: 800 },
    trace: 'retain-on-failure',
    launchOptions: foundExe ? { executablePath: foundExe } : {},
  },
})
