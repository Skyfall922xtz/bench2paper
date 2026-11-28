import { defineConfig, devices } from '@playwright/test';
import { fileURLToPath } from 'node:url';

const webDir = fileURLToPath(new URL('.', import.meta.url));
const projectDir = fileURLToPath(new URL('..', import.meta.url));
const apiOrigin = 'http://127.0.0.1:18100';
const webOrigin = 'http://127.0.0.1:15173';
const standalone = process.env.BENCH2PAPER_STANDALONE_HTML;
const demoDir = process.env.BENCH2PAPER_BROWSER_DEMO_DATA_DIR;
const dataDir = demoDir || '.bench2paper/browser-e2e-' + process.pid;

export default defineConfig({
  testDir: './e2e',
  testMatch: standalone ? '**/standalone-demo.spec.ts' : demoDir ? '**/offline-demo.spec.ts' : undefined,
  testIgnore: standalone || demoDir ? undefined : ['**/offline-demo.spec.ts', '**/standalone-demo.spec.ts'],
  timeout: 120_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  use: {
    ...devices['Desktop Chrome'],
    channel: 'chromium',
    launchOptions: { args: ['--disable-gpu'] },
    baseURL: webOrigin,
    trace: 'retain-on-failure',
  },
  webServer: standalone ? undefined : [
    {
      command: (demoDir ? '' : '.venv/bin/python -m demo.fixtures "$BENCH2PAPER_DATA_DIR/fixtures" && ') +
        '.venv/bin/python -m uvicorn api.main:app --host 127.0.0.1 --port 18100',
      cwd: projectDir,
      env: { BENCH2PAPER_DATA_DIR: dataDir, DEMO_MODE: demoDir ? '1' : '0', MPLBACKEND: 'Agg' },
      url: apiOrigin + '/health',
    },
    {
      command: 'npm run dev -- --host 127.0.0.1 --port 15173 --strictPort',
      cwd: webDir,
      env: { BENCH2PAPER_API_ORIGIN: apiOrigin },
      url: webOrigin,
    },
  ],
});
