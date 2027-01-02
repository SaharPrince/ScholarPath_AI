import { chromium } from "playwright";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const browser = await chromium.launch({ headless: true, ...(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {}) });
try {
  for (const viewport of [
    { name: "desktop", width: 1280, height: 900 },
    { name: "mobile", width: 375, height: 812 }
  ]) {
    const page = await browser.newPage({ viewport: { width: viewport.width, height: viewport.height } });
    const errors = [];
    page.on("pageerror", error => errors.push(String(error)));
    await page.route("**/api/scholarships**", route => route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify([{
        id: 501, title: "Workbench Scholarship", provider_name: "Example Foundation",
        source_name: "Example Foundation", source_url: "https://foundation.example.org/scholarship",
        application_url: "https://foundation.example.org/apply", application_status: "upcoming",
        status: "unverified", applicant_category: "student", funding_summary: "EUR 900 per month",
        deadline_text: "Applications close on 31 March 2027.",
        criteria: [{ requirement_text: "Master's applicants may apply.", evidence_url: "https://foundation.example.org/eligibility" }],
        evidence: [{ field_name: "funding", evidence_text: "EUR 900 per month for 12 months.", evidence_url: "https://foundation.example.org/scholarship" }]
      }])
    }));
    await page.route("**/api/verification/review-queue", route => route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({ total: 1, counts: { pending: 1, needs_recheck: 0, verified: 0 }, items: [{
        scholarship_id: 501, title: "Workbench Scholarship", provider_name: "Example Foundation",
        source_name: "Example Foundation", source_url: "https://foundation.example.org/scholarship",
        review_status: "pending", snapshot_fingerprint: "a".repeat(64), checks: []
      }] })
    }));
    await page.route("**/api/discovery-status", route => route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({ data_quality: {
        record_count: 1, funding: { count: 1, total: 1, percentage: 100 },
        deadline_or_schedule: { count: 1, total: 1, percentage: 100 },
        identified_applicant_group: { count: 1, total: 1, percentage: 100 }
      }})
    }));
    await page.goto("http://127.0.0.1:8000/verification_workbench.html");
    await page.getByRole("heading", { name: "Verify the facts before we verify the scholarship." }).waitFor();
    await page.getByText("Workbench Scholarship").first().waitFor();
    await page.getByLabel("Reviewer name").fill("Test Reviewer");
    for (const id of ["opportunity_identity", "provider_identity", "eligibility", "funding", "application_cycle", "application_route"]) {
      await page.locator("#outcome-" + id).selectOption("confirmed");
      await page.locator("#excerpt-" + id).fill("The official provider publishes this confirmed scholarship information for applicants.");
      await page.locator("#notes-" + id).fill("Checked against the current official provider page.");
      await page.locator('[data-stamp="' + id + '"]').click();
    }
    await page.locator("#decision").selectOption("verified");
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "Download review JSON" }).click()
    ]);
    assert.equal(download.suggestedFilename(), "scholarship-review-501.json");
    const downloadedPath = await download.path();
    assert.ok(downloadedPath, "download should be available to inspect");
    const reviewPayload = JSON.parse(await readFile(downloadedPath, "utf8"));
    assert.equal(reviewPayload.scholarship_id, 501);
    assert.equal(reviewPayload.decision, "verified");
    assert.equal(reviewPayload.checks.eligibility.evidence.length, 1);
    assert.equal(errors.length, 0, viewport.name + " browser errors: " + errors.join("; "));
    await page.close();
  }
} finally {
  await browser.close();
}
