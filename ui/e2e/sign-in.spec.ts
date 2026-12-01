import { accessible, expect, issuerService, localService, signInThroughIssuer, test, visit } from "./fixtures";

// AC-24: each role sees only what its grants allow. The API refuses the rest too, which the API tests check.
const ROLES = [
  { role: "a reader", user: "rita", groups: ["readers"], screens: ["Reports", "Graph", "Agreements", "Contracts"],
    refused: ["/issue", "/operations", "/diagnostics"] },
  { role: "an issuer", user: "isaac", groups: ["readers", "issuers"],
    screens: ["Reports", "Graph", "Agreements", "Contracts", "Issue a report"], refused: ["/operations", "/diagnostics"] },
  { role: "an operator", user: "otto", groups: ["operators"], screens: ["Operations", "Diagnostics"],
    refused: ["/reports", "/graph", "/contracts", "/issue"] },
  // The producer's grants come from its subject, as a machine client's do, and include no screen.
  { role: "a producer", user: "pilot-producer", groups: [], screens: [], refused: ["/graph", "/reports"] },
];

for (const { role, user, groups, screens, refused } of ROLES) {
  test(`AC-24: ${role} sees only what its grants allow`, async ({ page, policyViolations }) => {
    void policyViolations;
    await signInThroughIssuer(page, user, groups);
    const navigation = page.getByRole("navigation", { name: "Screens" });
    if (screens.length) {
      await expect(navigation.getByRole("link")).toHaveText(screens);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(screens[0]);
    } else {
      await expect(navigation).toHaveCount(0);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText("Nothing to show");
    }
    await accessible(page);
    for (const path of refused) {
      await visit(page, path);
      await expect(page.getByRole("heading", { level: 1 })).toHaveText("Not available");
    }
    await page.getByRole("button", { name: "Sign out" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Sign in to GLineage");
  });
}

test("AC-24: local sign-in signs in as a principal from the development auth file", async ({ page, policyViolations }) => {
  void policyViolations;
  await page.goto(`${localService}/ui/`);
  await expect(page.getByRole("heading", { name: "Development sign-in" })).toBeVisible();
  await accessible(page);
  await page.getByRole("button", { name: "Sign in as reader" }).click();
  await expect(page.getByRole("banner")).toContainText("Signed in as reader");
  await expect(page.getByRole("navigation", { name: "Screens" }).getByRole("link")).toHaveText(
    ["Reports", "Graph", "Agreements", "Contracts"]);
  await accessible(page);
});

test("AC-24: local sign-in is unavailable without development tokens", async ({ page, request, policyViolations }) => {
  void policyViolations;
  await page.goto(`${issuerService}/ui/`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Sign in to GLineage");
  await expect(page.getByRole("heading", { name: "Development sign-in" })).toHaveCount(0);
  await accessible(page);
  expect((await request.get(`${issuerService}/api/v1/local-sign-in`)).status()).toBe(404);
});
