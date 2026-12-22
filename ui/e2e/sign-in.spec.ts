import {
  accessible, completeIssuerSignIn, expect, heading, issuerService, localService, signInThroughIssuer, test, visit,
} from "./fixtures";

// AC-24: each role sees only what its grants allow. The API refuses the rest too, which the API tests check.
const ROLES = [
  { role: "a reader", user: "rita", groups: ["readers"],
    screens: ["Reports", "Graph", "Agreements", "Contracts", "Datasets", "Transfers"],
    refused: ["/issue", "/operations", "/discovery", "/diagnostics"] },
  { role: "an issuer", user: "isaac", groups: ["readers", "issuers"],
    screens: ["Reports", "Graph", "Agreements", "Contracts", "Datasets", "Transfers", "Issue a report"],
    refused: ["/operations", "/discovery", "/diagnostics"] },
  { role: "an operator", user: "otto", groups: ["operators"], screens: ["Operations", "Discovery", "Diagnostics"],
    refused: ["/reports", "/graph", "/contracts", "/datasets", "/endpoints", "/impact", "/transfers", "/issue"] },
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
    ["Reports", "Graph", "Agreements", "Contracts", "Datasets", "Transfers"]);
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

test("An expired sign-in leads back to the same page after signing in again", async ({ page, policyViolations }) => {
  void policyViolations;
  await signInThroughIssuer(page, "rita", ["readers"]);
  // From now on the API refuses the token, as it does once a token expires. Requests without one still pass.
  const refuse = "**/api/v1/**";
  await page.route(refuse, (route) => route.request().headers().authorization
    ? route.fulfill({ status: 401, contentType: "application/json",
      body: JSON.stringify({ code: "invalid_credentials", message: "A valid bearer token is required" }) })
    : route.continue());
  const address = "/reports?reportEnd=2026-11-23T12%3A00%3A00Z";
  await visit(page, address);
  await heading(page, "Sign in to GLineage");
  await expect(page.getByRole("status")).toHaveText("Your sign-in has expired. Sign in again to return to this page.");
  await accessible(page);
  await page.unroute(refuse);

  await completeIssuerSignIn(page, "rita", ["readers"]);
  await expect(page).toHaveURL(`${issuerService}/ui${address}`);
  await heading(page, "Reports");
  await expect(page.getByRole("heading", { name: "Issued reports for the report end 2026-11-23T12:00:00Z" })).toBeVisible();
});
