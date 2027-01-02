import { chromium } from "playwright";
import assert from "node:assert/strict";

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
        id: 42, title: "Command Center Scholarship", provider_name: "Example Foundation",
        source_name: "Example Foundation", source_url: "https://foundation.example.org/scholarship",
        application_url: "https://foundation.example.org/apply", application_status: "upcoming",
        status: "unverified", applicant_category: "student", funding_summary: "EUR 900 per month",
        deadline_text: "Applications close on 31 March 2027.",
        criteria: [{ criterion_type: "eligibility", criterion_label: "Study level", requirement_text: "Master's applicants may apply.", is_mandatory: true, evidence_url: "https://foundation.example.org/eligibility" }],
        evidence: [{ field_name: "required_documents", evidence_text: "Applicants must submit a current transcript and proof of enrolment.", evidence_url: "https://foundation.example.org/scholarship" }]
      }])
    }));
    await page.route("**/api/sources", route => route.fulfill({ status: 200, contentType: "application/json", body: "[]" }));
    await page.route("**/api/discovery-status", route => route.fulfill({
      status: 200, contentType: "application/json",
      body: JSON.stringify({ status: "complete", partial: false, total_sources: 1, completed_sources: 1, pages_attempted: 1, pages_succeeded: 1 })
    }));
    await page.route("**/api/discovery-changes**", route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ events: [] }) }));
    await page.route("**/api/germany-guide", route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ sections: [] }) }));
    await page.route("**/api/currency-rates**", route => route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ detail: "Unavailable" }) }));
    await page.goto("http://127.0.0.1:8000/");
    await page.getByRole("heading", { name: "My Applications" }).waitFor();
    assert.equal(await page.locator("#commandSavedCount").innerText(), "0");
    await page.locator('button[data-save-item="42"]').click();
    await page.waitForFunction(() => document.querySelector("#commandSavedCount")?.textContent === "1");
    assert.equal(await page.locator("#commandList").getByText("Command Center Scholarship").count(), 1);
    await page.locator('[data-command-open]').click();
    const tracker = page.locator('#cards details.application-tracker').first();
    await tracker.waitFor();
    assert.equal(await tracker.evaluate(node => node.open), true);
    assert.equal(errors.length, 0, viewport.name + " browser errors: " + errors.join("; "));
    await page.close();
  }
} finally {
  await browser.close();
}
