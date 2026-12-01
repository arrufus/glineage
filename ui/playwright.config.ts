import { defineConfig, devices } from "@playwright/test";

// tools/interface_tests.py starts the services and the test identity provider, and passes their addresses.
export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  retries: 0,
  workers: 1,
  reporter: [["list"]],
  use: { trace: "retain-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
