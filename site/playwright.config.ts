import { defineConfig, devices } from '@playwright/test';

// End-to-end tests run against the built site (`vite preview`) with the real data.
// PW_CHANNEL=chrome uses an installed Chrome instead of Playwright's own Chromium.
const channel = process.env.PW_CHANNEL;
// PW_PORT and PW_GROWTH_PORT choose other ports, so a run never meets a server of somebody else.
const PORT = Number(process.env.PW_PORT ?? 4173);
const GROWTH_PORT = Number(process.env.PW_GROWTH_PORT ?? 4174);
const BASE = process.env.BASE_PATH ?? '';

export default defineConfig({
	testDir: 'tests/e2e',
	timeout: 60_000,
	expect: { timeout: 20_000 },
	fullyParallel: true,
	retries: process.env.CI ? 1 : 0,
	reporter: process.env.CI ? [['github'], ['list']] : 'list',
	use: { ...devices['Desktop Chrome'], ...(channel ? { channel } : {}), trace: 'retain-on-failure' },
	projects: [
		{ name: 'site', testIgnore: /growth\.spec\.ts/, use: { baseURL: `http://localhost:${PORT}${BASE}/` } },
		{ name: 'growth', testMatch: /growth\.spec\.ts/, use: { baseURL: `http://localhost:${GROWTH_PORT}/` } }
	],
	webServer: [
		{ command: `npm run preview -- --port ${PORT} --strictPort`, url: `http://localhost:${PORT}${BASE}/`, reuseExistingServer: !process.env.CI, timeout: 60_000 },
		{ command: `node scripts/serve-static.mjs .variants/growth/build ${GROWTH_PORT}`, url: `http://localhost:${GROWTH_PORT}/`, reuseExistingServer: !process.env.CI, timeout: 60_000 }
	]
});
