import { defineConfig } from '@playwright/test';

export default defineConfig({
  testDir: './e2e',
  timeout: 180_000,
  expect: {timeout: 15_000},
  workers: 1,
  reporter: 'list',
  use: {
    browserName: 'chromium',
    headless: true,
    viewport: {width: 1366, height: 900},
    // Secrets are entered during tests. Do not record traces or screenshots containing them.
    trace: 'off',
    screenshot: 'off',
    video: 'off',
  },
});
