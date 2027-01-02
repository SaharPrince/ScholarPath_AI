import { chromium } from "playwright";
import assert from "node:assert/strict";

const sourceUrl = "https://www.rosalux.de/stiftung/studienwerk/stipendien/promotionsstipendium";
const expectedSummary =
  "Provide proof of very good German-language skills at B2 level, even if your dissertation is written in English";

const scholarship = [{
  id: 42,
  title: "Rosa Luxemburg Doctoral Scholarship",
  provider_name: "Rosa-Luxemburg-Stiftung",
  country: "Germany",
  study_destination: "Germany",
  deadline_text: "Not stated by the provider",
  funding_summary: "Monatliche finanzielle Unterstützung.",
  application_status: "unknown",
  status: "unverified",
  source_name: "Rosa-Luxemburg-Stiftung",
  source_url: sourceUrl,
  evidence: [{
    field_name: "required_documents",
    evidence_text: "Current enrollment certificate\nMotivation letter: Include your study plan and goals\nTranscript & degree certificates: Current transcript to evaluate progress and academic merit As a master student submit a copy of Bachelor degree certificate As a PhD student submit a copy of Master degree certificate without transcript.\nSpecial circumstances proof: If applicable, a medical certificate or evidence of financial need.",
    evidence_url: sourceUrl
  }],
  source_metadata: {
    unavailable_pages: [
      { url: "https://www.rosalux.de/official-requirements", reason: "blocked: HTTP 403 [http_status=403; redirect_target=none]" }
    ]
  },
  data_quality_warnings: ["Provider copy conflicted with the curated registry; registry attribution was retained."],
  application_url: "javascript:alert(1)",
  applicant_category: "doctoral",
  criteria: [
    {
      id: "42-1",
      criterion_type: "language_requirements",
      criterion_label: "German language proficiency",
      requirement_text:
        "Sehr gute Deutschkenntnisse (Nachweis des Spracherwerbs - Niveau B2, auch wenn die Dissertation auf Englisch verfasst wird)",
      is_mandatory: true,
      evidence_url: sourceUrl
    },
    {
      id: "42-2",
      criterion_type: "selection_criteria",
      criterion_label: "Social engagement",
      requirement_text:
        "ausgeprägtes gesellschaftliches Engagement im Sinne der Rosa-Luxemburg-Stiftung",
      is_mandatory: false,
      evidence_url: "data:text/html,<script>alert(1)</script>"
    },
    {
      id: "42-3",
      criterion_type: "eligibility",
      criterion_label: "Credential URL",
      requirement_text: "A third-party application portal.",
      is_mandatory: true,
      evidence_url: "https://user:password@official.example/eligibility"
    },
    {
      id: "42-4",
      criterion_type: "eligibility",
      criterion_label: "Application timing",
      requirement_text: "Anträge müssen bis zum 15. Oktober eingereicht werden.",
      is_mandatory: true,
      evidence_url: "javascript:alert(1)"
    },
    {
      id: "42-5",
      criterion_type: "eligibility",
      criterion_label: "Professional certification",
      requirement_text: "Applicants must hold a current professional certification and provide a certificate when requested.",
      is_mandatory: true,
      evidence_url: "javascript:alert(1)"
    }
  ]
}];

async function assertTextContrast(page, selector, label, pseudo = null, minimum = 4.5) {
  const target = page.locator(selector).first();
  if (!(await target.isVisible())) return;
  const measurement = await target.evaluate((element, pseudoSelector) => {
    const parse = value => {
      const parts = String(value || "").match(/[\d.]+/g);
      if (!parts || parts.length < 3) return null;
      return [
        Number(parts[0]),
        Number(parts[1]),
        Number(parts[2]),
        parts.length > 3 ? Number(parts[3]) : 1
      ];
    };
    const blend = (foreground, background) => {
      const alpha = foreground[3];
      return [
        foreground[0] * alpha + background[0] * (1 - alpha),
        foreground[1] * alpha + background[1] * (1 - alpha),
        foreground[2] * alpha + background[2] * (1 - alpha)
      ];
    };
    const layers = [];
    const layerDetails = [];
    for (let node = element; node; node = node.parentElement) {
      const style = getComputedStyle(node);
      const rawBackground = style.backgroundColor;
      const color = parse(rawBackground);
      layerDetails.push({
        tag: node.tagName,
        className: typeof node.className === "string" ? node.className : "",
        background: rawBackground,
        inlineBackground: node.style?.getPropertyValue("background-color") || "",
        inlinePriority: node.style?.getPropertyPriority("background-color") || ""
      });
      if (color && color[3] > 0) layers.push(color);
    }
    let background = [11, 17, 16];
    for (let index = layers.length - 1; index >= 0; index -= 1) {
      background = blend(layers[index], background);
    }
    const foreground = parse(getComputedStyle(element, pseudoSelector || null).color);
    const luminance = color => {
      const channels = color.map(value => value / 255).map(value =>
        value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
      );
      return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
    };
    const light = Math.max(luminance(foreground), luminance(background));
    const dark = Math.min(luminance(foreground), luminance(background));
    return {
      foreground: foreground.map(Math.round),
      background: background.map(Math.round),
      layerDetails,
      ratio: (light + 0.05) / (dark + 0.05)
    };
  }, pseudo);
  assert.ok(
    measurement.ratio >= minimum,
    label + " must meet " + minimum + ":1 contrast; got " +
      measurement.ratio.toFixed(2) + ":1 (" +
      measurement.foreground.join(",") + " on " +
      measurement.background.join(",") + "); layers=" +
      JSON.stringify(measurement.layerDetails)
  );
}

const browser = await chromium.launch({ headless: true, ...(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {}) });
try {
  for (const viewport of [
    { name: "desktop", width: 1280, height: 900 },
    { name: "mobile", width: 375, height: 812 }
  ]) {
    const page = await browser.newPage({ viewport: { width: viewport.width, height: viewport.height } });
    const consoleErrors = [];
    const pageErrors = [];
    page.on("console", message => {
      if (message.type() === "error") consoleErrors.push(message.text());
    });
    page.on("pageerror", error => pageErrors.push(String(error)));
    await page.route("**/api/scholarships**", route => route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(scholarship)
    }));
    await page.route("**/api/sources", route => route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([{ name: "Rosa-Luxemburg-Stiftung" }])
    }));
    await page.route("**/api/currency-rates**", route => {
      if (viewport.name === "mobile") {
        return route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Exchange rates are temporarily unavailable." })
        });
      }
      const url = new URL(route.request().url());
      const amount = Number(url.searchParams.get("amount") || 1);
      const from = url.searchParams.get("from_currency") || "PKR";
      const to = url.searchParams.get("to_currency") || "EUR";
      const rates = { PKR: 1, EUR: 0.003, USD: 0.004 };
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          amount, from_currency: from, to_currency: to,
          rate: rates[to] / rates[from],
          converted_amount: amount * rates[to] / rates[from],
          updated_at: "2026-12-28T00:00:00+00:00",
          next_update_at: "2026-12-29T00:00:00+00:00",
          notice: "Showing the last successful rate snapshot because the source could not be refreshed.",
          source: { name: "Test provider", url: "https://example.com" },
          is_stale: true
        })
      });
    });

    await page.route("**/api/discovery-status", route => route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        status: "partial",
        partial: true,
        total_sources: 5,
        completed_sources: 3,
        scan_completed_at: "2027-01-01T10:40:00+00:00",
        pages_attempted: 8,
        pages_succeeded: 6,
        pages_unavailable: 1,
        pages_cancelled: 1,
        failed_sources: [],
        timed_out_sources: ["Slow official provider"],
        sources_with_unavailable_pages: ["Restricted provider"],
        source_issues: [
          { source_name: "Restricted provider", url: "https://restricted.example/scholarships", reason: "blocked", http_status: 403, message: "HTTP 403" }
        ]
      })
    }));

    await page.route("**/api/discovery-changes**", route => route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({updated_at:"2027-01-02T08:00:00Z",events:[{
        event_id:"deadline-fixture",field:"deadline",change_type:"updated",summary:"Deadline information changed",priority:"high",
        title:"Rosa Luxemburg Doctoral Scholarship",provider:"Rosa-Luxemburg-Stiftung",
        previous_value:"Deadline: 31 March 2027",current_value:"Deadline: 30 April 2027",
        detected_at:"2027-01-02T08:00:00Z",evidence_url:sourceUrl
      },{
        event_id:"funding-unrelated-fixture",field:"funding",change_type:"updated",summary:"Funding information changed",priority:"medium",
        title:"Unrelated University Fellowship",provider:"Example University",
        previous_value:"EUR 400 per month",current_value:"EUR 500 per month",
        detected_at:"2027-01-02T07:30:00Z",evidence_url:"https://example.edu/fellowship"
      }]})
    }));

    const selectedTestType = viewport.name === "desktop" ? "gre" : "hat";
    const selectedScoreField = selectedTestType === "gre" ? "gre_score" : "hat_score";
    const selectedScore = selectedTestType === "gre" ? 315 : 65;
    const selectedScoreLabel = selectedTestType === "gre" ? "What was your GRE score?" : "What was your HEC-HAT score?";
    let matchRequestCount = 0;
    const alternativeTestScoreResult = {
      total: 1,
      likely_eligible: 0,
      needs_more_information: 1,
      not_eligible: 0,
      notice: "Preliminary matching only.",
      results: [{
        id: 501,
        title: "Adaptive Test Scholarship",
        provider_name: "Official Provider",
        deadline_text: "Not stated",
        source_url: sourceUrl,
        match_status: "needs_more_information",
        checks_passed: 0,
        checks_unknown: 1,
        checks: [{
          criterion_label: "GRE / HEC-HAT",
          requirement_text: "Applicants need a GRE score of at least 300 or a HEC-HAT score of at least 60.",
          status: "unknown",
          explanation: "Add your GRE or HEC-HAT score to check this alternative requirement.",
          evidence_url: sourceUrl
        }]
      }]
    };
    await page.route("**/api/match", async route => {
      matchRequestCount += 1;
      const submitted = route.request().postDataJSON();
      if (matchRequestCount === 1) {
        assert.equal(submitted.age, undefined, "empty visible age should stay out of the first request");
        assert.equal(submitted.nationality, "Pakistani", "visible starter answers should be submitted");
        assert.equal(submitted.current_education_level, "intermediate", "visible education level should be submitted");
        assert.equal(submitted.target_study_level, "bachelors", "visible target level should be submitted");
        for (const hiddenField of ["cgpa", "residence_country", "current_university_name", "domicile_region", "doctoral_admission_confirmed", "academic_percentage", "education_field", "german_language_level", "professional_experience_years", "admission_confirmed"]) {
          assert.equal(hiddenField in submitted, false, hiddenField + " must stay out of the first match request when hidden, disabled, or empty");
        }
        return route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            total: 1,
            likely_eligible: 0,
            needs_more_information: 1,
            not_eligible: 0,
            notice: "Preliminary matching only.",
            results: [{
              id: 501,
              title: "Adaptive Test Scholarship",
              provider_name: "Official Provider",
              deadline_text: "Not stated",
              source_url: sourceUrl,
              match_status: "needs_more_information",
              checks_passed: 0,
              checks_unknown: 1,
              checks: [{
                criterion_label: "Age limit",
                requirement_text: "Applicants must meet the provider's age limit.",
                status: "unknown",
                explanation: "Add your age to check the published age limit.",
                evidence_url: sourceUrl
              }]
            }]
          })
        });
      }
      if (matchRequestCount === 2) {
        assert.equal(submitted.age, 20, "the adaptive answer should be included in the next matching request");
        return route.fulfill({status:200,contentType:"application/json",body:JSON.stringify(alternativeTestScoreResult)});
      }
      if (matchRequestCount === 3) {
        assert.equal(submitted.test_score_type, selectedTestType, "the selected test type should be submitted");
        assert.equal(submitted[selectedScoreField], undefined, "the score should be asked separately");
        return route.fulfill({status:200,contentType:"application/json",body:JSON.stringify(alternativeTestScoreResult)});
      }
      assert.equal(submitted.test_score_type, selectedTestType);
      assert.equal(submitted[selectedScoreField], selectedScore, "the selected test score should be submitted under the correct field");
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          total: 1,
          likely_eligible: 1,
          needs_more_information: 0,
          not_eligible: 0,
          open_opportunities: 0,
          upcoming_opportunities: 1,
          closed_opportunities: 1,
          unknown_application_status: 1,
          shortlisted_only_opportunities: 1,
          discontinued_opportunities: 1,
          notice: "Preliminary matching only.",
          results: [{
            id: 501,
            title: "Adaptive Test Scholarship",
            provider_name: "Official Provider",
            deadline_text: "Not stated",
            application_status: "closed",
            verification_status: "unverified",
            source_url: "javascript:alert(1)",
            match_status: "likely_eligible",
            checks_passed: 1,
            checks_unknown: 0,
            checks: [{
              criterion_label: "Test criterion",
              requirement_text: "A published condition.",
              status: "unknown",
              explanation: "Confirm the condition with the provider.",
              evidence_url: "javascript:alert(1)"
            }]
          }]
        })
      });
    });

    await page.route("**/api/germany-guide", route => route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        version: "2026-11-22",
        country: "Germany",
        notice: "Confirm details with official authorities.",
        sections: [{
          id: "flight-from-pakistan",
          title: "Travelling from Pakistan to Germany",
          subtitle: "Prepare before departure.",
          items: [{
            title: "Pack your documents",
            bullets: ["Keep your passport and admission letter in hand luggage.", "", "   "],
            links: [
              { label: "Official travel guidance", url: "https://www.make-it-in-germany.com/" },
              { label: "Unsafe test link", url: "javascript:alert(1)" },
              { label: "Credential URL", url: "https://user:password@example.com/" }
            ]
          }]
        }]
      })
    }));

    const assertUniqueLandmarks = async phase => {
      const { counts, duplicateIds } = await page.evaluate(() => {
        const selectors = {
          profileForm: "#profileForm",
          currencyPanel: "#currency-panel",
          footer: "footer",
          hero: ".hero",
          discoveryCoverage: "#discoveryCoverage",
          germanyGuide: "#germany-guide",
          guideAccordion: "#guideAccordion",
          overlay: "#overlay"
        };
        const result = {};
        for (const [name, selector] of Object.entries(selectors)) {
          result[name] = document.querySelectorAll(selector).length;
        }
        const seen = new Map();
        const duplicates = new Set();
        for (const element of document.querySelectorAll("[id]")) {
          const id = element.id;
          if (seen.has(id)) duplicates.add(id);
          seen.set(id, true);
        }
        return { counts: result, duplicateIds: [...duplicates] };
      });
      for (const [name, count] of Object.entries(counts)) {
        assert.equal(count, 1, phase + ": landmark " + name + " must appear exactly once");
      }
      assert.deepEqual(duplicateIds, [], phase + ": page must not contain duplicate element IDs");
    };
    await page.goto("http://127.0.0.1:8000/", { waitUntil: "domcontentloaded" });
    await assertUniqueLandmarks("initial load");
    const originalTheme = await page.evaluate(() => document.documentElement.getAttribute("data-theme"));
    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"));
    const lightPalette = await page.evaluate(() => {
      const style = getComputedStyle(document.documentElement);
      return {
        ink: style.getPropertyValue("--ink").trim(),
        paper: style.getPropertyValue("--paper").trim(),
        green: style.getPropertyValue("--green").trim(),
        mint: style.getPropertyValue("--green2").trim(),
        gold: style.getPropertyValue("--gold").trim()
      };
    });
    assert.deepEqual(lightPalette, {
      ink: "#172b25", paper: "#f5f8f5", green: "#176b55", mint: "#e3f3e9", gold: "#e8b65d"
    }, "light theme must restore the original green, mint and gold palette");
    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "dark"));
    const darkPalette = await page.evaluate(() => {
      const style = getComputedStyle(document.documentElement);
      return {
        ink: style.getPropertyValue("--ink").trim(),
        paper: style.getPropertyValue("--paper").trim(),
        green: style.getPropertyValue("--green").trim(),
        mint: style.getPropertyValue("--green2").trim(),
        gold: style.getPropertyValue("--gold").trim()
      };
    });
    assert.deepEqual(darkPalette, {
      ink: "#e8f1eb", paper: "#111b17", green: "#8bd1a7", mint: "#213a2d", gold: "#e5bd73"
    }, "dark theme must restore the original green, mint and gold palette");
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.addStyleTag({ content: "#heroSearch{transition:none!important;animation:none!important}" });
    await page.evaluate(() => applyTheme("dark"));
    const darkHeroCta = await page.locator("#heroSearch").evaluate(element => {
      const style = getComputedStyle(element);
      return {
        background: style.backgroundColor,
        color: style.color,
        theme: document.documentElement.dataset.theme,
        inlineStyle: element.getAttribute("style"),
        rootCta: getComputedStyle(document.documentElement).getPropertyValue("--hero-cta-bg").trim(),
        matchesDarkRoot: element.matches(':root[data-theme="dark"] #heroSearch'),
        matchesDarkSearchbox: element.matches(':root[data-theme="dark"] .searchbox #heroSearch')
      };
    });
    assert.equal(darkHeroCta.background, "rgb(22, 134, 83)",
      "dark-theme search CTA must use the restored green primary background: " + JSON.stringify(darkHeroCta));
    assert.equal(darkHeroCta.color, "rgb(255, 255, 255)",
      "dark-theme Explore CTA must retain white foreground contrast");
    await page.evaluate(theme => {
      if (theme === null) document.documentElement.removeAttribute("data-theme");
      else document.documentElement.setAttribute("data-theme", theme);
    }, originalTheme);
    if (viewport.name === "mobile") {
      const heroHeadingOverflow = await page.locator(".hero h1").evaluate(element =>
        element.scrollWidth > element.clientWidth
      );
      assert.equal(heroHeadingOverflow, false, "mobile hero headline must fit without horizontal clipping");

      const readNavbarGeometry = () => page.evaluate(() => {
        const toggle = document.querySelector("#themeToggle");
        const badge = document.querySelector(".navnote");
        const bounds = element => {
          const rect = element.getBoundingClientRect();
          return { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom,
            width: rect.width, height: rect.height };
        };
        const toggleBounds = bounds(toggle);
        const badgeBounds = bounds(badge);
        const badgeVisible = getComputedStyle(badge).display !== "none" &&
          badgeBounds.width > 0 && badgeBounds.height > 0;
        const overlap = badgeVisible &&
          toggleBounds.left < badgeBounds.right &&
          toggleBounds.right > badgeBounds.left &&
          toggleBounds.top < badgeBounds.bottom &&
          toggleBounds.bottom > badgeBounds.top;
        const sameRow = badgeVisible &&
          toggleBounds.top < badgeBounds.bottom &&
          toggleBounds.bottom > badgeBounds.top;
        return {
          toggleVisible: toggleBounds.width > 0 && toggleBounds.height > 0,
          badgeVisible,
          overlap,
          sameRow
        };
      });

      for (const [width, badgeShouldBeVisible] of [
        [320, false],
        [375, false],
        [440, false],
        [500, true]
      ]) {
        await page.setViewportSize({ width, height: viewport.height });
        const navbar = await readNavbarGeometry();
        assert.equal(navbar.toggleVisible, true,
          width + "px mobile navbar must keep the theme toggle visible");
        assert.equal(navbar.badgeVisible, badgeShouldBeVisible,
          width + "px mobile navbar badge visibility must match available space");
        assert.equal(navbar.overlap, false,
          width + "px mobile theme toggle and status badge bounding boxes must not overlap");
        if (badgeShouldBeVisible) {
          assert.equal(navbar.sameRow, true,
            width + "px mobile toggle and status badge must share one row");
        }
      }
      await page.setViewportSize({ width: viewport.width, height: viewport.height });
    }
    assert.equal(await page.locator("#resultCount").getAttribute("aria-live"), "polite", "catalogue result changes should be announced");
    assert.equal(await page.locator("#guideNotice").getAttribute("role"), "status", "guide loading and error messages should be announced");
    await page.waitForSelector(".card");
    await page.waitForFunction(() => document.querySelector("#changeFeed")?.textContent.includes("Deadline information changed"));
    assert.match(await page.locator("#changeFeed").innerText(), /31 March 2027/);
    assert.match(await page.locator("#changeFeed").innerText(), /30 April 2027/);
    assert.equal(await page.locator("#changeFeed article.change-item").filter({hasText:"Deadline information changed"}).locator("a.change-evidence").getAttribute("href"), sourceUrl,
      "change entries must link to their HTTPS official evidence URL");
    assert.equal(await page.locator("#changeSavedOnlyToggle").isDisabled(), true,
      "saved-only change filtering must stay disabled until the visitor has a shortlist");
    await assertUniqueLandmarks("after catalogue render");
    assert.equal(await page.locator(".stats .stat").count(), 4, "the homepage must retain all four catalogue health metrics");
    assert.equal(await page.locator("#totalCount").innerText(), "1", "the headline catalogue count must show all loaded scholarship listings");
    assert.equal(await page.locator("#openCount").innerText(), "0", "the open count must be independent of the current search filters");
    assert.equal(await page.locator("#sourceCount").innerText(), "1", "the homepage must show connected official websites");
    assert.equal(await page.locator("#pageCount").innerText(), "6 / 8", "the homepage must show official-page scan coverage");
    assert.match(await page.locator(".stat").nth(2).innerText(), /Official websites connected/);
    const cardGridColumns = await page.locator("#cards").evaluate(element =>
      getComputedStyle(element).gridTemplateColumns.trim().split(/\s+/).length
    );
    assert.equal(cardGridColumns, viewport.name === "desktop" ? 2 : 1,
      "scholarship cards must use a wide two-column desktop layout and a single mobile column");
    if (viewport.name === "desktop") {
      const cardWidth = await page.locator(".card").first().evaluate(element => element.getBoundingClientRect().width);
      assert.ok(cardWidth >= 560, "desktop scholarship cards must be wide enough to read without cramped columns");
    }
    await page.locator(".status-explainer > summary").click();
    const legendText = await page.locator("#statusLegend").innerText();
    assert.match(legendText, /Open/, "status legend must explain open opportunities");
    assert.match(legendText, /Unknown/, "status legend must explain unknown application status");
    assert.match(legendText, /Review pending/, "status legend must explain why extracted records still need independent review");
    const catalogueCard = page.locator(".card").first();
    const catalogueCardText = await catalogueCard.innerText();
    assert.match(catalogueCardText, /Unknown/, "unknown application availability must remain visible before expansion");
    assert.match(catalogueCardText, /Review pending/, "pending independent review must remain visible before expansion");
    assert.equal(await catalogueCard.locator(".scholarship-accordion").count(), 0,
      "scholarship cards must not hide their core details behind an accordion");
    assert.equal(await catalogueCard.locator(".meta").isVisible(), true,
      "destination and deadline must be visible immediately");
    assert.equal(await catalogueCard.locator(".funding").isVisible(), true,
      "funding details must be visible immediately");
    assert.equal(await catalogueCard.locator(".detailbtn").isVisible(), true,
      "the eligibility action must remain visible on the card");
    const saveButton = catalogueCard.locator(".savebtn");
    assert.equal(await saveButton.getAttribute("aria-pressed"), "false",
      "new catalogue items should start unsaved");
    await saveButton.click();
    assert.equal(await catalogueCard.locator(".savebtn").getAttribute("aria-pressed"), "true",
      "saving a scholarship should update its visible state");
    assert.equal(await page.locator("#savedCount").innerText(), "1",
      "the saved count should update immediately");
    assert.match(await page.locator("#savedNotice").innerText(), /Saved in this browser/,
      "the UI should explain that the shortlist is browser-local");
    assert.equal(await page.locator("#changeSavedOnlyToggle").isEnabled(), true,
      "the personalized update filter should become available after saving a scholarship");
    assert.equal(await page.locator("#changeSavedOnlyToggle").innerText(), "Saved updates · 1",
      "the saved update count should include the matching official-source change");
    await page.locator("#changeSavedOnlyToggle").click();
    assert.equal(await page.locator("#changeSavedOnlyToggle").getAttribute("aria-pressed"), "true",
      "the personalized filter should switch to saved scholarship changes");
    assert.equal(await page.locator("#changeFeed .change-item").count(), 1,
      "saved-only mode must exclude changes for other scholarships");
    assert.match(await page.locator("#changeFeed").innerText(), /Deadline information changed/);
    assert.doesNotMatch(await page.locator("#changeFeed").innerText(), /Unrelated University Fellowship/);
    const changedSourceUrlMatch = await page.evaluate(() => {
      const saved = readSavedScholarships()[0];
      const changed = { ...latestDiscoveryChangeEvents[0], source_url: "https://www.rosalux.de/new-scholarship-path" };
      return discoveryEventMatchesSaved(changed, saved);
    });
    assert.equal(changedSourceUrlMatch, true,
      "a unique provider/title identity should keep alerts attached when the official source URL changes");
    const ambiguousIdentityMatch = await page.evaluate(() => {
      const saved = savedScholarships[0];
      savedScholarships.push({ ...saved, key: saved.key + "|ambiguous-copy", sourceUrl: "https://other.example/same-title" });
      const changed = { ...latestDiscoveryChangeEvents[0], source_url: "https://www.rosalux.de/another-new-path" };
      const matched = discoveryEventMatchesSaved(changed, saved);
      savedScholarships.pop();
      return matched;
    });
    assert.equal(ambiguousIdentityMatch, false,
      "provider/title fallback must reject ambiguous duplicates instead of attaching a false alert");
    assert.match(await catalogueCard.locator(".change-alert").innerText(), /1 source update/,
      "the saved scholarship card should display its source-update badge");
    await page.locator("#changeSavedOnlyToggle").click();
    assert.equal(await page.locator("#changeSavedOnlyToggle").getAttribute("aria-pressed"), "false",
      "the global change feed should remain available");
    await page.locator("#savedOnlyToggle").click();
    assert.equal(await page.locator("#savedOnlyToggle").getAttribute("aria-pressed"), "true",
      "the Saved control should switch to the shortlist");
    assert.equal(await page.locator(".card").count(), 1,
      "the Saved view should contain the saved opportunity");
    assert.match(await page.locator("#resultCount").innerText(), /1 saved opportunity/);

    const tracker = page.locator(".application-tracker").first();
    await tracker.locator("summary").click();
    await tracker.locator('[data-tracker-field="applicationStage"]').selectOption("preparing");
    await tracker.locator('[data-tracker-field="nextAction"]').fill("Request an updated transcript");
    await tracker.locator('[data-tracker-field="nextActionDate"]').evaluate((control, value) => {
      const nativeSetter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
      nativeSetter.call(control, value);
      control.dispatchEvent(new Event("input", { bubbles: true }));
      control.dispatchEvent(new Event("change", { bubbles: true }));
    }, "2027-03-20");
    const savedTrackerData = await page.evaluate(() => JSON.parse(localStorage.getItem("scholarpath:saved-scholarships:v1") || "[]")[0]);
    assert.equal(savedTrackerData.applicationStage, "preparing",
      "application stage should persist with the saved scholarship");
    assert.equal(savedTrackerData.nextAction, "Request an updated transcript",
      "the student's next action should persist locally");
    assert.equal(savedTrackerData.nextActionDate, "2027-03-20",
      "the student's own target date should persist separately from the provider deadline");
    assert.match(await tracker.innerText(), /personal target, not the provider deadline/i,
      "the tracker must distinguish personal planning dates from official deadlines");

    const readiness = page.locator(".application-readiness").first();
    assert.equal(await readiness.isVisible(), true,
      "saved opportunities should expose an application readiness checklist");
    await readiness.locator("summary").click();
    assert.equal(await readiness.locator("[data-readiness-field='status']").count(), 6,
      "all six extracted document entries should start active before applicability is reviewed");
    const mastersDocument = readiness.locator('[data-readiness-item-card="provider-doc-0-2-condition-0"]');
    const phdDocument = readiness.locator('[data-readiness-item-card="provider-doc-0-2-condition-1"]');
    assert.match(await mastersDocument.innerText(), /Master's students or applicants/,
      "the Master's document should retain its provider-published study-level condition");
    assert.match(await phdDocument.innerText(), /PhD or doctoral students/,
      "the doctoral document should retain its provider-published study-level condition");
    await mastersDocument.locator('[data-readiness-field="applicability"]').selectOption("not_applicable");
    assert.equal(await readiness.locator(".readiness-not-applicable").isVisible(), true,
      "documents marked not applicable should move out of the active checklist");
    assert.equal(await readiness.locator(".readiness-not-applicable [data-readiness-item-card='provider-doc-0-2-condition-0']").count(), 1,
      "excluded items should remain accessible and reversible");
    await phdDocument.locator('[data-readiness-field="applicability"]').selectOption("applies");
    await readiness.locator('[data-readiness-item="provider-doc-0-1"][data-readiness-field="status"]').selectOption("in_progress");
    await readiness.locator('[data-readiness-item="provider-doc-0-2-condition-1"][data-readiness-field="status"]').selectOption("ready");
    assert.equal(await readiness.locator("[data-readiness-field='status']").count(), 5,
      "a not-applicable document must not be counted in active checklist work");
    assert.match(await readiness.locator("[data-readiness-progress]").innerText(), /1 \/ 5 ready · 1 not applicable/,
      "progress should exclude items the applicant marked not applicable");
    const sensitiveDocument = readiness.locator('[data-readiness-item-card="provider-doc-0-3"]');
    assert.equal(await sensitiveDocument.locator('[data-readiness-field="applicability"]').count(), 0,
      "sensitive circumstances must not receive an applicability question");
    assert.match(await sensitiveDocument.innerText(), /review it privately with the provider/i,
      "sensitive conditional instructions should be left for private provider review");
    const savedReadinessData = await page.evaluate(() => JSON.parse(localStorage.getItem("scholarpath:saved-scholarships:v1") || "[]")[0].readinessItems);
    assert.equal(savedReadinessData.find(item => item.id === "provider-doc-0-1").status, "in_progress",
      "checklist progress should persist in browser-local storage");
    assert.equal(savedReadinessData.find(item => item.id === "provider-doc-0-2-condition-1").status, "ready",
      "each document item should preserve its own progress");
    assert.equal(savedReadinessData.find(item => item.id === "provider-doc-0-2-condition-0").applicability, "not_applicable",
      "non-sensitive applicability choices should persist locally");
    assert.equal(savedReadinessData.find(item => item.id === "provider-doc-0-2-condition-1").applicability, "applies",
      "applicability should be stored separately from document progress");
    assert.equal(savedReadinessData.find(item => item.id === "provider-doc-0-3").applicability, null,
      "sensitive conditions must not store an applicant applicability answer");
    assert.equal(await readiness.locator("a").first().getAttribute("href"), sourceUrl,
      "each checklist item should link to the supporting official source");
    assert.match(await readiness.innerText(), /does not collect or upload documents/i,
      "the checklist must explain that document files are not collected or uploaded");
    const conditionChange = await page.evaluate(source => {
      const saved = { readinessItems: [{
        id: "provider-doc-0-0", label: "For Master's students", details: "Submit a grade conversion certificate.",
        evidenceUrl: source, condition: { label: "Master's students or applicants", kind: "study_level", sensitive: false },
        applicability: "not_applicable", status: "ready"
      }] };
      const current = { source_url: source, evidence: [{
        field_name: "required_documents", evidence_text: "For PhD students: Submit a grade conversion certificate.", evidence_url: source
      }] };
      reconcileReadinessItems(saved, current);
      return saved.readinessItems[0];
    }, sourceUrl);
    assert.equal(conditionChange.applicability, "needs_review",
      "a changed provider condition must clear the old applicability choice");
    assert.equal(conditionChange.status, "not_started",
      "a changed provider condition must reset document progress");
    assert.match(conditionChange.condition.label, /PhD or doctoral students/);

    const notRequiredItems = await page.evaluate(source => extractApplicationReadinessItems({
      source_url: source, criteria: [{
        id: "not-required", criterion_label: "Motivation and recommendation letters",
        requirement_text: "A CV, motivation letter and recommendation letter are not required and are not positively considered when submitted.",
        evidence_url: source
      }]
    }), sourceUrl);
    assert.equal(notRequiredItems.length, 0,
      "explicitly not-required documents must not be added to the checklist");
    await page.locator("#savedOnlyToggle").click();

    scholarship[0].id = Number(scholarship[0].id) + 1;
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.waitForSelector(".card");
    assert.equal(await page.locator("#savedCount").innerText(), "1",
      "saved scholarships should survive a page reload");
    assert.equal(await page.locator(".card .savebtn").getAttribute("aria-pressed"), "true",
      "saved state should use a stable source key rather than the catalogue's temporary numeric ID");
    await page.locator("#savedOnlyToggle").click();
    const restoredTracker = page.locator(".application-tracker").first();
    await restoredTracker.locator("summary").click();
    assert.equal(await restoredTracker.locator('[data-tracker-field="applicationStage"]').inputValue(), "preparing",
      "application stage should survive reloads and catalogue ID changes");
    assert.equal(await restoredTracker.locator('[data-tracker-field="nextAction"]').inputValue(), "Request an updated transcript",
      "the next action should survive reloads");
    assert.equal(await restoredTracker.locator('[data-tracker-field="nextActionDate"]').inputValue(), "2027-03-20",
      "the personal target date should survive reloads");
    const restoredReadiness = page.locator(".application-readiness").first();
    await restoredReadiness.locator(":scope > summary").click();
    assert.equal(await restoredReadiness.locator('[data-readiness-item="provider-doc-0-1"][data-readiness-field="status"]').inputValue(), "in_progress",
      "checklist progress should survive reloads and catalogue ID changes");
    assert.equal(await restoredReadiness.locator('.readiness-not-applicable [data-readiness-item="provider-doc-0-2-condition-0"][data-readiness-field="applicability"]').inputValue(), "not_applicable",
      "applicant-selected applicability should survive reloads");
    assert.equal(await restoredReadiness.locator('[data-readiness-item="provider-doc-0-2-condition-1"][data-readiness-field="applicability"]').inputValue(), "applies",
      "the applicable study-level choice should survive reloads");
    await page.locator("#savedOnlyToggle").click();

    const currentRows = scholarship;
    await page.evaluate(() => { allScholarships = []; render(); });
    await page.locator("#savedOnlyToggle").click();
    await page.waitForSelector(".saved-stale");
    assert.match(await page.locator(".saved-stale").innerText(), /Not in latest catalogue/,
      "a saved item missing from the newest snapshot must be marked stale, not silently deleted");
    assert.equal(await page.locator(".saved-stale a").first().getAttribute("href"), sourceUrl,
      "stale saved items must retain a safe link to their official source");
    const archivedReadiness = page.locator(".saved-stale .application-readiness");
    if (!(await archivedReadiness.evaluate(details => details.open))) {
      await archivedReadiness.locator(":scope > summary").click();
    }
    assert.equal(await archivedReadiness.locator('.readiness-not-applicable [data-readiness-item="provider-doc-0-2-condition-0"][data-readiness-field="applicability"]').inputValue(), "not_applicable",
      "applicability choices should remain attached to archived saved scholarships");
    assert.equal(await archivedReadiness.locator('[data-readiness-item="provider-doc-0-2-condition-1"][data-readiness-field="status"]').inputValue(), "ready",
      "conditional document progress should remain attached when a scholarship disappears from the latest snapshot");
    assert.match(await archivedReadiness.innerText(), /not eligibility decisions/i);
    await page.locator(".saved-stale .application-tracker summary").click();
    assert.equal(await page.locator(".saved-stale .application-tracker [data-tracker-field='applicationStage']").inputValue(), "preparing",
      "application progress must remain attached when an opportunity disappears from the latest catalogue");
    assert.equal(await page.locator(".saved-stale .application-tracker [data-tracker-field='nextAction']").inputValue(), "Request an updated transcript",
      "stale saved items must retain the student's personal next action");
    await page.locator(".saved-stale .remove-saved").click();
    assert.equal(await page.locator("#savedCount").innerText(), "0",
      "removing a saved archive item should update its count");
    assert.equal(await page.evaluate(() => JSON.parse(localStorage.getItem("scholarpath:saved-scholarships:v1") || "[]").length), 0,
      "removing a saved item should clear it from browser storage");
    await page.locator("#savedOnlyToggle").click();
    await page.evaluate(rows => { allScholarships = rows; render(); }, currentRows);
    await page.waitForSelector(".card .detailbtn");
    await page.locator(".detailbtn").first().click();
    assert.equal(await page.evaluate(() => document.activeElement?.id), "close", "opening the detail dialog should move focus to its close control");
    const catalogueDetailText = await page.locator("#detailBody").innerText();
    assert.match(catalogueDetailText, /Source verification/, "detail view must expose source verification state");
    assert.match(catalogueDetailText, /Not independently verified/, "detail view must explain that extracted records are still awaiting independent review");
    assert.match(catalogueDetailText, /Source checked/, "detail view must expose when ScholarPath last fetched the official page");

    const eligibilitySummary = page.locator("#detailBody .all-requirements > summary");
    await eligibilitySummary.click();
    const certificationTerm = page.locator('#detailBody .glossary-term[data-glossary-term="certification"]').first();
    const certificateTerm = page.locator('#detailBody .glossary-term[data-glossary-term="certificate"]').first();
    assert.equal(await certificationTerm.isVisible(), true, "technical eligibility terms must be visibly clickable");
    assert.equal(await certificateTerm.isVisible(), true, "related terms must have their own explanations");
    await certificationTerm.click();
    const termHelp = page.locator("#eligibilityTermHelp");
    assert.equal(await termHelp.isVisible(), true, "clicking a technical term must show its plain-language explanation");
    const termHelpText = await termHelp.innerText();
    assert.match(termHelpText, /a certificate is the document/i, "the explanation must distinguish the certificate document");
    assert.match(termHelpText, /certification is the assessment or recognised status/i, "the explanation must define certification separately");
    assert.match(termHelpText, /course-completion certificate alone may not satisfy/i, "the explanation must warn that the two are not interchangeable");
    const helpBounds = await termHelp.evaluate(element => {
      const rect = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      return {
        x: rect.left, y: rect.top, width: rect.width, height: rect.height,
        display: style.display, visibility: style.visibility
      };
    });
    assert.ok(helpBounds.width > 0 && helpBounds.height > 0 &&
      helpBounds.display !== "none" && helpBounds.visibility === "visible" &&
      helpBounds.x >= 0 && helpBounds.y >= 0 &&
      helpBounds.x + helpBounds.width <= viewport.width &&
      helpBounds.y + helpBounds.height <= viewport.height,
      "the term explanation must have visible dimensions inside the viewport: " + JSON.stringify(helpBounds));
    await page.keyboard.press("Escape");
    assert.equal(await termHelp.isVisible(), false, "Escape must dismiss only the term explanation");
    assert.equal(await page.locator("#overlay").evaluate(element => element.classList.contains("show")), true,
      "dismissing term help must leave the scholarship details open");
    assert.equal(await page.evaluate(() => document.activeElement?.dataset?.glossaryTerm), "certification",
      "dismissing term help should return focus to the word that opened it");

    await page.evaluate(() => applyTheme("dark"));
    const darkSurfaceColors = await page.evaluate(() => ({
      theme: document.documentElement.dataset.theme,
      trigger: getComputedStyle(document.querySelector(".select-trigger")).backgroundColor,
      profile: getComputedStyle(document.querySelector("#profilePanel")).backgroundColor,
      triggerInline: document.querySelector(".select-trigger")?.getAttribute("style"),
      profileInline: document.querySelector("#profilePanel")?.getAttribute("style"),
      triggerMatches: document.querySelector(".select-trigger")?.matches(':root[data-theme="dark"] .select-trigger'),
      profileMatches: document.querySelector("#profilePanel")?.matches(':root[data-theme="dark"] #profilePanel')
    }));
    assert.equal(darkSurfaceColors.trigger, "rgb(23, 35, 30)",
      "dark-mode dropdown must restore its deep-green surface: " + JSON.stringify(darkSurfaceColors));
    assert.equal(darkSurfaceColors.profile, "rgb(18, 27, 24)",
      "dark-mode profile panel must restore its deep-green surface: " + JSON.stringify(darkSurfaceColors));
    for (const [selector, label] of [
      ["#statusLegend", "dark-mode status legend"],
      [".search-icon", "dark-mode search icon"],
      [".select-trigger .select-chevron", "dark-mode dropdown chevron"],
      [".select-trigger .select-value", "dark-mode dropdown selected value"],
      [".select-trigger", "dark-mode dropdown trigger"],
      ['#profileForm .profile-field label span[style*="#7b8983"]', "dark-mode optional-field label"],
      ['#profileForm .profile-field label span[style*="#a34a3c"]', "dark-mode required-field label"],
      [".guide-accordion > summary", "dark-mode preparation-guide heading"]
    ]) {
      await assertTextContrast(page, selector, label);
    }
    await assertTextContrast(page, ".guide-accordion > summary", "dark-mode guide expand indicator", "::after");
    await assertTextContrast(page, "#detailBody .requirements-intro", "dark-mode detail introduction");
    await assertTextContrast(page, "#detailBody .requirement-group > h4", "dark-mode requirement group heading");
    await assertTextContrast(page, "#detailBody .criterion a", "dark-mode official evidence link");
    await assertTextContrast(page, "#detailBody details summary", "dark-mode original-source toggle");
    assert.equal(await page.locator(".card .provenance").count(), 0, "provenance must stay out of catalogue cards");
    await page.locator("#close").focus();
    await page.keyboard.press("Shift+Tab");
    assert.equal(await page.evaluate(() => document.querySelector("#overlay .drawer")?.contains(document.activeElement)), true,
      "Shift+Tab should wrap to the last focusable detail control");
    await page.keyboard.press("Tab");
    assert.equal(await page.evaluate(() => document.activeElement?.id), "close", "Tab should wrap to the first dialog control");
    await page.locator("#detailBody .source-notes > summary").click();
    await page.locator("#detailBody .provenance summary").click();
    const provenanceText = await page.locator("#detailBody .provenance").innerText();
    assert.match(provenanceText, /Source provenance/, "provenance details must be available inside the detail view");
    assert.match(provenanceText, /Access blocked/, "detail provenance must label blocked source pages");
    assert.match(provenanceText, /Data quality note/, "detail provenance must show source quality warnings");
    await page.locator("#close").click();
    assert.equal(await page.evaluate(() => document.activeElement?.classList.contains("detailbtn")), true, "closing the dialog should restore focus to its opener");
    await page.waitForFunction(() => !document.querySelector("#overlay")?.classList.contains("show"));
    const visibleDropdownTrigger = page.locator(".select-trigger:visible").first();
    if (await visibleDropdownTrigger.count()) {
      await visibleDropdownTrigger.hover();
      await page.waitForFunction(() =>
        getComputedStyle(document.querySelector(".select-trigger:hover")).backgroundColor === "rgb(32, 55, 43)"
      );
      await assertTextContrast(page, ".select-trigger .select-chevron", "dark-mode hovered dropdown chevron");
      await visibleDropdownTrigger.click();
      await page.locator(".select-menu").waitFor({ state: "visible" });
      await assertTextContrast(page, ".select-menu .select-option", "dark-mode dropdown option");
      await page.keyboard.press("Escape");
      await page.locator(".select-menu").waitFor({ state: "detached" });
    }
    const sensitiveFollowUp = await page.evaluate(() => adaptiveNextQuestion([{
      title: "Private eligibility condition",
      checks: [{status:"unknown",explanation:"The provider lists a personal, political, or sensitive circumstance. This matcher does not ask you to disclose it; review the official condition privately with the provider."}]
    }]));
    assert.equal(sensitiveFollowUp, null, "sensitive provider conditions must not trigger an applicant question");
    const unclearThresholdFollowUp = await page.evaluate(() => adaptiveNextQuestion([{
      title: "Unclear test-score threshold",
      checks: [{status:"unknown",explanation:"The source does not state clear GRE and HEC-HAT score thresholds; confirm the accepted alternative with the provider."}]
    }]));
    assert.equal(unclearThresholdFollowUp, null, "unclear score thresholds must be reviewed with the provider rather than prompting for a score");

    await page.waitForFunction(() => document.querySelector(".guide-section") !== null);
    await page.waitForFunction(() => document.querySelector("#discoveryCoverage")?.textContent?.includes("Some official pages could not be reached"));
    assert.match(await page.locator("#discoveryCoverage").innerText(), /Last snapshot:/);
    assert.match(await page.locator("#discoveryCoverage").innerText(), /6 of 8 pages checked successfully/);
    assert.equal(await page.locator("#copyrightYear").innerText(), String(new Date().getFullYear()),
      "the footer must display the current year");
    assert.equal(await page.locator("#discoveryCoverage details").getAttribute("open"), null,
      "partial-scan coverage banner must be collapsed by default");
    assert.equal(await page.locator("#discoveryCoverage details p").first().isVisible(), false,
      "partial-scan source diagnostics must stay hidden until expanded");
    await page.locator("#discoveryCoverage details summary").click();
    const coverageDetails = await page.locator("#discoveryCoverage").innerText();
    assert.match(coverageDetails, /Slow official provider/);
    assert.match(coverageDetails, /Restricted provider — Access blocked \(HTTP 403\)/, "coverage details must label blocked sources explicitly");

    if (viewport.name === "desktop") {
      await page.waitForFunction(() => document.querySelector("#currencyResult strong")?.textContent?.length > 0);
      assert.match(await page.locator("#currencyResult").innerText(), /EUR/);
      assert.match(await page.locator("#currencyAsOf").innerText(), /Last successful rates:/);
      if (await page.locator(".currency-stale").count()) {
        await assertTextContrast(page, ".currency-stale", "dark-mode stale exchange-rate notice");
      }
      assert.match(await page.locator("#currencySourceText").innerText(), /Last successful update/);
      assert.match(await page.locator("#currencyNote").innerText(), /last successful rate snapshot/);
      await page.locator("#currencySwap").click();
      await page.waitForFunction(() => document.querySelector("#currencyResult strong")?.textContent?.length > 0);
      assert.equal(await page.locator("#currencyFrom").inputValue(), "EUR");
      assert.equal(await page.locator("#currencyTo").inputValue(), "PKR");
    } else {
      await page.waitForFunction(() => document.querySelector("#currencyResult")?.textContent === "");
      assert.equal(await page.locator("#currency-panel").isVisible(), false,
        "an unavailable exchange-rate source must omit the currency widget");
      assert.equal(await page.locator("#currencyResult.currency-error").count(), 0,
        "the unavailable currency state must not render a prominent error box");
    }

    const profileTop = await page.locator("#profilePanel").evaluate(element => element.getBoundingClientRect().top);
    const catalogueTop = await page.locator("#explore-section").evaluate(element => element.getBoundingClientRect().top);
    const guideTop = await page.locator("#guideAccordion").evaluate(element => element.getBoundingClientRect().top);
    assert.ok(profileTop < guideTop, "the matching form must appear above the preparation guide");
    assert.ok(catalogueTop < guideTop, "the scholarship catalogue must appear above the preparation guide");
    assert.equal(await page.locator("#guideAccordion").getAttribute("open"), null,
      "the 29-task preparation guide must be collapsed by default");
    assert.match(await page.locator("#guideAccordion > summary").innerText(), /Germany checklist/);
    await page.locator("#guideAccordion > summary").click();
    await page.locator("#germanyGuideTitle").waitFor({ state: "visible" });
    await assertTextContrast(page, ".guide-section summary", "dark-mode guide-step heading");
    await assertTextContrast(page, ".guide-section summary", "dark-mode guide-step expand indicator", "::after");
    assert.match(await page.locator("#germanyGuideTitle").innerText(), /Germany preparation guide/);
    assert.match(await page.locator(".guide-section summary").innerText(), /Travelling from Pakistan/);
    assert.equal(await page.locator(".guide-topic li").count(), 1, "blank guide bullets must not render empty list items");
    assert.equal(await page.locator("footer li").count(), 0, "the footer must not render list items above the copyright notice");
    assert.equal(await page.locator(".guide-links a").count(), 1, "unsafe guide URLs must not become links");
    assert.match(await page.locator(".guide-links a").first().getAttribute("href"), /^https:\/\//);
    const guideTask = page.locator("[data-guide-task]");
    await guideTask.check();
    assert.equal(await page.locator("#guideProgressText").innerText(), "All steps completed");
    await guideTask.uncheck();
    assert.match(await page.locator("#guideProgressText").innerText(), /0 of 1 steps completed/);
    await guideTask.check();
    assert.equal(await page.locator("#guideProgressText").innerText(), "All steps completed");
    const cardEnglishFunding = page.locator(".card .english-source-copy");
    assert.equal(await cardEnglishFunding.count(), 1, "scholarship cards must show an English funding summary");
    assert.match(await cardEnglishFunding.innerText(), /Monthly financial support/);
    const cardFundingSource = page.locator(".card .original-wording");
    assert.equal(await cardFundingSource.count(), 1, "raw funding source text must be hidden behind its toggle");
    assert.equal(await cardFundingSource.getAttribute("open"), null, "original funding wording must stay collapsed by default");
    assert.equal(await cardFundingSource.locator("summary").innerText(), "View original source text");
    await cardFundingSource.locator("summary").click();
    assert.match(await cardFundingSource.locator("p").innerText(), /Monatliche finanzielle Unterstützung/);

    const englishDisplayExamples = await page.evaluate(() => ({
      title: displayScholarshipTitle(
        "Deutschlandstipendium – University of Göttingen",
        "University of Göttingen – Deutschlandstipendium"
      ),
      funding: englishSourceText(
        "Die finanzielle Förderung beträgt 992 Euro. Die Kosten für die Krankenversicherung werden übernommen. Stipendiat:innen mit Kind erhalten zusätzlich 255 Euro im Monat.",
        "Funding"
      ),
      deadline: englishSourceText(
        "Der Zugang zu unserem Bewerbungsportal ist zwischen dem 15.04.-15.06.2026 geöffnet.",
        "Application deadline"
      ),
      trainingRule: englishSourceText(
        "einen staatlich anerkannten Ausbildungsberuf erlernen - als Orientierung dient das aktuelle Lexikon der Ausbildungsberufe",
        "Training"
      ),
      legalStatus: englishSourceText(
        "zu dem in § 8 des Berufsausbildungsgesetzes (BAföG) genannten Personenkreis gehören und",
        "Eligibility"
      ),
      followUpRule: englishSourceText(
        "Zur Auslegung der Fördervoraussetzungen nach Ziffer 1 bis 3 gilt Folgendes: Die Förderfähigkeit beschränkt sich nicht auf das Absolvieren einer Erstausbildung.",
        "Eligibility"
      ),
      rosaTiming: englishSourceText(
        "Sie befinden sich zum Zeitpunkt der Bewerbung nicht länger als 15 Monate in Deutschland. Ausnahme: Sie haben bereits in Deutschland studiert – z. B. Bachelorabschluss - oder sich gezielt auf das Studium vorbereitet.",
        "Study timing"
      )
    }));
    assert.match(englishDisplayExamples.title, /^Germany Scholarship at University of Göttingen/);
    assert.match(englishDisplayExamples.funding, /€992 per month/);
    assert.match(englishDisplayExamples.deadline, /15 April to 15 June 2026/);
    assert.match(englishDisplayExamples.trainingRule, /occupation officially recognised/);
    assert.match(englishDisplayExamples.legalStatus, /Section 8 of Germany's student-aid law/);
    assert.match(englishDisplayExamples.followUpRule, /not limited to applicants undertaking their first vocational training programme/);
    assert.match(englishDisplayExamples.rosaTiming, /must not have been in Germany for more than 15 months/);

    await page.locator("button.detailbtn").click();
    await page.waitForSelector("#overlay.show");

    assert.equal(await page.locator("#detailBody .all-requirements").getAttribute("open"), null, "eligibility details should be collapsed by default");
    await page.locator("#detailBody .all-requirements > summary").click();
    assert.notEqual(await page.locator("#detailBody .all-requirements").getAttribute("open"), null, "all requirements should remain available on demand");
    assert.equal(await page.locator(".criterion-copy").first().innerText(), expectedSummary);
    const groupHeadings = await page.locator(".requirement-group h4").allInnerTexts();
    assert.deepEqual(groupHeadings, ["Mandatory requirements", "Other information"]);

    const drawerWidth = await page.locator(".drawer").evaluate(el => el.getBoundingClientRect().width);
    assert.ok(drawerWidth <= viewport.width + 1, viewport.name + ": detail panel exceeds viewport width");
    const horizontalOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    assert.equal(horizontalOverflow, false, viewport.name + ": page has horizontal overflow");

    assert.equal(await page.locator("#detailBody .source-notes").getAttribute("open"), null, "source diagnostics should stay out of the default view");
    const detailEnglishFunding = page.locator("#detailBody .fact .english-source-copy");
    assert.equal(await detailEnglishFunding.count(), 1, "detail panels must show English funding before original wording");
    assert.match(await detailEnglishFunding.innerText(), /Monthly financial support/);
    const detailFundingSource = page.locator("#detailBody .fact .original-wording");
    assert.equal(await detailFundingSource.count(), 1, "detail funding text must also remain collapsed");
    assert.equal(await detailFundingSource.getAttribute("open"), null, "detail original wording must remain collapsed by default");
    const original = page.locator("#detailBody .requirement-group .original-wording");
    assert.equal(await original.count(), 5, "language, social-engagement, application-timing, portal and certification summaries must preserve source wording");
    const originalChecks = [
      [/Sehr gute Deutschkenntnisse/, "B2 language wording"],
      [/ausgeprägtes gesellschaftliches Engagement/, "social-engagement wording"],
      [/A third-party application portal/, "third-party portal wording"],
      [/Anträge müssen bis zum 15\. Oktober/, "untranslated application deadline"],
      [/professional certification and provide a certificate/, "professional certification and certificate wording"]
    ];
    for (const [pattern, label] of originalChecks) {
      const detail = original.filter({ hasText: pattern });
      assert.equal(await detail.count(), 1, viewport.name + ": missing original source wording (" + label + ")");
      assert.equal(await detail.locator("summary").innerText(), "View original source text");
      await detail.locator("summary").click();
      assert.notEqual(await detail.getAttribute("open"), null, viewport.name + ": original wording did not expand (" + label + ")");
      assert.match(await detail.locator("p").innerText(), pattern);
    }
    const displayedCriteria = (await page.locator(".criterion-copy").allInnerTexts()).join(" ");
    assert.match(displayedCriteria, /gesellschaftliches Engagement|social and political issues|strong civic engagement/i,
      "the German social-engagement criterion must remain visible in the requirements list");

    const evidenceHref = await page.locator(".criterion a").first().getAttribute("href");
    const sourceHref = await page.locator(".links a").first().getAttribute("href");
    assert.equal(evidenceHref, sourceUrl);
    assert.equal(sourceHref, sourceUrl);
    assert.equal(await page.locator(".links a").count(), 1, "unsafe application URLs must be omitted");
    assert.equal(await page.locator(".requirements-inner .criterion a").count(), 1, "unsafe eligibility-evidence URLs must be omitted");
    assert.equal(await page.locator('a[href^="javascript:"], a[href^="data:"], a[href*="@"]').count(), 0, "unsafe schemes and embedded URL credentials must be omitted");
    await page.locator("#close").click();
    await page.waitForFunction(() => !document.querySelector("#overlay")?.classList.contains("show"));

    assert.equal(await page.locator('#profileForm label[for="profile-nationality"]').count(), 1, "profile inputs should have associated labels");
    assert.equal(await page.locator('#profileForm label[for="profile-current_education_level"]').count(), 1, "study-level select should have an associated label");
    const fieldWrapper = name => page.locator('#profileForm [name="' + name + '"]').locator("xpath=ancestor::div[contains(@class,'profile-field')][1]");
    assert.equal(await page.locator(".advanced-profile").getAttribute("open"), null, "optional fields should be collapsed on first visit");
    for (const name of ["education_field", "german_language_level", "professional_experience_years", "residence_country", "admission_confirmed", "current_university_name", "domicile_region"]) {
      assert.equal(await fieldWrapper(name).isVisible(), false, name + " should start hidden until its prerequisites are met");
    }
    assert.equal(await page.locator('#profileForm [name="nationality"]').isVisible(), true, "nationality should remain in the short starter form");
    assert.equal(await page.locator('#profileForm [name="current_education_level"]').isVisible(), true, "highest education should remain in the short starter form");
    assert.equal(await page.locator('#profileForm [name="target_study_level"]').isVisible(), true, "target study level should remain in the short starter form");
    assert.equal(await page.locator('#profileForm [name="age"]').isVisible(), true, "age should appear below the required starter fields");
    assert.equal(await page.locator('#profileForm [name="current_education_level"]').getAttribute("required"), "", "highest education must be required");
    await page.locator(".advanced-profile > summary").click();
    assert.notEqual(await page.locator(".advanced-profile").getAttribute("open"), null, "optional details should expand on request");
    assert.match(await page.locator(".privacy-note").innerText(), /never ask for sensitive personal details/i);
    await page.locator('#profileForm [name="nationality"]').focus();
    await assertTextContrast(page, "#profileForm .profile-field:focus-within label", "dark-mode focused field label");
    const education = page.locator('#profileForm [name="current_education_level"]');
    const marksField = fieldWrapper("academic_percentage");
    const cgpaField = fieldWrapper("cgpa");
    await education.selectOption("intermediate");
    assert.equal(await marksField.isVisible(), true, "Intermediate applicants should see percentage marks");
    assert.equal(await cgpaField.isVisible(), false, "Intermediate applicants should not see CGPA");
    assert.equal(await fieldWrapper("education_field").isVisible(), true, "education field should appear after selecting a level");
    assert.equal(await fieldWrapper("german_language_level").isVisible(), false, "language level must wait for required core answers");
    await education.selectOption("bachelors");
    assert.equal(await marksField.isVisible(), false, "University applicants should not see school percentage marks");
    assert.equal(await cgpaField.isVisible(), true, "University applicants should see CGPA");
    await education.selectOption("intermediate");
    await page.locator('#profileForm [name="nationality"]').fill("Pakistani");
    await page.locator('#profileForm [name="target_study_level"]').selectOption("bachelors");
    for (const name of ["german_language_level", "professional_experience_years", "admission_confirmed"]) {
      assert.equal(await fieldWrapper(name).isVisible(), true, name + " should appear after required core answers are complete");
    }
    await page.evaluate(() => {
      document.querySelector('#profileForm [name="cgpa"]').value = "3.9";
      document.querySelector('#profileForm [name="residence_country"]').value = "Pakistan";
    });
    await page.locator("#matchButton").click();
    await page.waitForSelector("#adaptiveContinue");
    assert.equal(await page.locator("#matchResults h3").innerText(), "One more thing");
    assert.equal(await page.locator('#matchResults label[for="adaptiveAnswer"]').innerText(), "How old are you?");
    assert.equal(await page.locator("#adaptiveAnswer").getAttribute("aria-describedby"), "adaptiveScholarship");
    assert.equal(await page.locator("#adaptiveAnswer").getAttribute("step"), "1", "age is a whole-number input and must use integer increments");
    assert.equal(await page.locator("#matchResults input").count(), 1, "only one adaptive question should be shown at a time");
    await page.locator("#matchResults input").fill("20");
    await page.locator("#adaptiveContinue").click();
    await page.waitForFunction(() => document.querySelector("#adaptiveLabel")?.textContent === "Which test score would you like to use?");
    await page.locator("#adaptiveAnswer").selectOption(selectedTestType);
    await page.locator("#adaptiveContinue").click();
    await page.waitForFunction(expected => document.querySelector("#adaptiveLabel")?.textContent === expected, selectedScoreLabel);
    await page.locator("#adaptiveAnswer").fill(String(selectedScore));
    await page.locator("#adaptiveContinue").click();
    await page.waitForFunction(() => document.querySelector("#matchResults h3")?.textContent === "Your scholarship matches");
    assert.equal(await page.locator("#explore-section").isVisible(), true,
      "the full scholarship catalogue must remain available after matching results render");
    assert.equal(matchRequestCount, 4, "each adaptive answer should trigger exactly one fresh match");
    await page.locator(".match-breakdown > summary").click();
    const matchResultsText = await page.locator("#matchResults").innerText();
    assert.match(matchResultsText, /Adaptive Test Scholarship/);
    assert.match(matchResultsText, /Closed — published criteria appear to fit/, "closed rounds must not be presented as actionable");
    assert.match(matchResultsText, /source unverified/, "eligibility fit must remain distinct from source verification");
    assert.match(matchResultsText, /Closed rounds/, "application availability must be counted separately from criteria fit");
    assert.match(matchResultsText, /1 upcoming · 1 unknown/, "upcoming and unknown application states must be visible in the summary");
    assert.match(matchResultsText, /1 shortlisted · 1 discontinued/, "restricted and discontinued rounds must be visible in the summary");
    const staleCoverage = await page.evaluate(() => {
      const target = document.getElementById("discoveryCoverage");
      target.textContent = "";
      renderDiscoveryCoverage({status:"stale",stale_age_seconds:120});
      return target.innerText;
    });
    assert.match(staleCoverage, /last updated about 2 mins ago/i);
    assert.match(staleCoverage, /application dates need a fresh check/);
    const dedupedCoverage = await page.evaluate(() => {
      const target = document.getElementById("discoveryCoverage");
      target.textContent = "";
      renderDiscoveryCoverage({
        status: "partial",
        partial: true,
        pages_succeeded: 1,
        pages_attempted: 2,
        timed_out_sources: ["Same provider"],
        failed_sources: [],
        sources_with_unavailable_pages: ["Same provider"]
      });
      const text = target.textContent;
      return { text, occurrences: (text.match(/Same provider/g) || []).length };
    });
    assert.equal(dedupedCoverage.occurrences, 1,
      "a source must not appear in both Timed out and Pages unavailable");
    assert.doesNotMatch(dedupedCoverage.text, /Pages unavailable/,
      "duplicate unavailable entry must be removed after the timed-out group claims the source");
    assert.match(matchResultsText, /Mandatory criteria not met/, "failed criteria must not be phrased as a final provider decision");
    await page.locator("#matchResults button[data-match]").click();
    await page.waitForSelector("#overlay.show");
    const matchDetailText = await page.locator("#detailBody").innerText();
    assert.match(matchDetailText, /Application status/);
    assert.match(matchDetailText, /Closed — published criteria appear to fit/);
    assert.match(matchDetailText, /Source verification/);
    assert.match(matchDetailText, /Not independently verified/);
    assert.equal(await page.locator("#detailBody a").count(), 0, "unsafe match-result source and evidence URLs must be omitted");
    assert.equal(await page.locator('a[href^="javascript:"], a[href^="data:"]').count(), 0);
    await page.locator("#close").click();
    await page.waitForFunction(() => !document.querySelector("#overlay")?.classList.contains("show"));

    await page.evaluate(() => adaptiveRenderResults({
      total:0,likely_eligible:0,needs_more_information:0,not_eligible:0,
      results:[],notice:"Preliminary matching only."
    }));
    const noCatalogueResults = await page.locator("#matchResults").innerText();
    assert.match(noCatalogueResults, /No opportunities were found for this study level/);
    assert.match(noCatalogueResults, /not a decision about your eligibility overall/);

    await page.evaluate(() => adaptiveRenderResults({
      total:2,likely_eligible:0,needs_more_information:0,not_eligible:2,
      results:[],notice:"Preliminary matching only."
    }));
    const noMatchingResults = await page.locator("#matchResults").innerText();
    assert.match(noMatchingResults, /Every opportunity checked failed at least one published mandatory criterion/);
    assert.match(noMatchingResults, /not a provider decision/);

    await page.evaluate(() => adaptiveRenderResults({
      total:1,likely_eligible:1,needs_more_information:0,not_eligible:0,
      results:[{
        id:777,title:"Saved from Match Results",provider_name:"Example Provider",
        source_url:"https://provider.example/scholarship",application_status:"upcoming",
        verification_status:"unverified",match_status:"likely_eligible"
      }]
    }));
    const matchSave = page.locator("#matchResults button[data-match-save]").first();
    assert.equal(await matchSave.isDisabled(), false,
      "a match with a safe official source should be saveable directly from the results");
    await matchSave.click();
    assert.equal(await matchSave.getAttribute("aria-pressed"), "true",
      "saving from match results should update the match action immediately");
    assert.equal(await page.locator("#savedCount").innerText(), "1",
      "saving from match results should update the common shortlist count");
    assert.equal(await page.evaluate(() => JSON.parse(localStorage.getItem("scholarpath:saved-scholarships:v1") || "[]")[0].title), "Saved from Match Results",
      "match-result saves should use the same browser-local shortlist");
    await matchSave.click();
    assert.equal(await matchSave.getAttribute("aria-pressed"), "false",
      "the match-result action should also remove a saved opportunity");
    assert.equal(await page.locator("#savedCount").innerText(), "0");

    await page.evaluate(() => {
      const base = allScholarships[0];
      const extra = [
        {
          id: 99001, title: "University Merit Award", provider_name: "Example University",
          source_url: "https://example.edu/merit-award", application_url: "https://example.edu/merit-apply",
          application_status: "open", status: "unverified", deadline_text: "30 April 2027",
          funding_summary: "EUR 600 per month for one year", study_destination: "Germany",
          applicant_category: "Master's students",
          last_checked_at: "2027-01-02T06:00:00Z",
          criteria: [
            {criterion_label:"Nationality",criterion_type:"nationality",requirement_text:"Applicants must hold Pakistani nationality.",is_mandatory:true,evidence_url:"https://example.edu/eligibility"},
            {criterion_label:"Academic merit",criterion_type:"selection_criteria",requirement_text:"Strong academic performance is preferred.",is_mandatory:false,evidence_url:"https://example.edu/selection"}
          ]
        },
        {
          id: 99002, title: "Research Excellence Grant", provider_name: "Research Foundation",
          source_url: "https://research.example/grant", application_url: "",
          application_status: "upcoming", status: "verified", deadline_text: "Applications open in September 2027",
          funding_summary: "EUR 1,200 per month, subject to provider confirmation", study_destination: "Germany",
          applicant_category: "Doctoral candidates", last_checked_at: "2027-01-01T06:00:00Z",
          criteria: [
            {criterion_label:"Research proposal",criterion_type:"research_proposal",requirement_text:"Submit a project proposal approved by the host department.",is_mandatory:true,evidence_url:"https://research.example/criteria"}
          ]
        },
        {
          id: 99003, title: "City Study Support", provider_name: "City Education Office",
          source_url: "https://city.example/support", application_url: "",
          application_status: "unknown", status: "unverified", deadline_text: "",
          funding_summary: "", study_destination: "Germany", applicant_category: "",
          criteria: []
        }
      ];
      allScholarships.push(...extra);
      render();
    });
    const compareButtons = page.locator("#cards button[data-compare-item]");
    assert.equal(await compareButtons.count(), 4,
      "the catalogue should expose a compare action on each current scholarship card");
    await compareButtons.nth(0).click();
    assert.equal(await page.locator("#compareTray").isVisible(), true,
      "selecting the first scholarship should reveal the comparison tray");
    assert.equal(await page.locator("#openCompare").isDisabled(), true,
      "comparison must require at least two scholarships");
    await compareButtons.nth(1).click();
    await compareButtons.nth(2).click();
    assert.equal(await page.locator("#compareTrayTitle").innerText(), "3 of 3 selected");
    assert.equal(await page.locator("#openCompare").isDisabled(), false,
      "two or more selected scholarships should enable comparison");
    await compareButtons.nth(3).click();
    assert.equal(await compareButtons.nth(3).getAttribute("aria-pressed"), "false",
      "the selection limit must reject a fourth scholarship");
    assert.match(await page.locator("#compareTrayMessage").innerText(), /up to three opportunities/i);
    await page.locator("#openCompare").click();
    await page.waitForSelector("#overlay.show");
    assert.equal(await page.locator("#detailTitle").innerText(), "Compare scholarships");
    const comparisonText = await page.locator("#detailBody").innerText();
    assert.match(comparisonText, /University Merit Award/);
    assert.match(comparisonText, /Research Excellence Grant/);
    assert.match(comparisonText, /EUR 600 per month/);
    assert.match(comparisonText, /EUR 1,200 per month/);
    assert.match(comparisonText, /Mandatory/);
    assert.ok(comparisonText.includes("Preference / information"));
    assert.match(comparisonText, /Not stated by the provider/);
    assert.equal(await page.locator("#detailBody .compare-matrix thead th").count(), 4,
      "the comparison should show one label column and three scholarship columns");
    assert.equal(await page.locator('#detailBody a[href^="javascript:"], #detailBody a[href^="data:"]').count(), 0,
      "comparison evidence must use the existing safe HTTPS link policy");
    await page.locator("#close").click();
    await page.locator("#clearCompare").click();
    assert.equal(await page.locator("#compareTray").isVisible(), false,
      "clearing comparison should hide the temporary tray");
    assert.equal(await page.locator("#cards button[data-compare-item][aria-pressed=true]").count(), 0,
      "clearing comparison should reset all card controls");
    await assertUniqueLandmarks("after interactions");
    const unexpectedConsoleErrors = consoleErrors.filter(text =>
      !(viewport.name === "mobile" && /Failed to load resource.*503/.test(text))
    );
    assert.deepEqual(unexpectedConsoleErrors, [], "browser console must have no unexpected errors");
    assert.deepEqual(pageErrors, [], "page must have no uncaught errors");
    await page.close();
  }
} finally {
  await browser.close();
}

process.stdout.write("Scholarship detail and adaptive eligibility browser checks passed at desktop and mobile viewports.\n");
