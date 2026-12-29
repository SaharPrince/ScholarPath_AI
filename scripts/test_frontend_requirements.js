const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");

const html = fs.readFileSync(path.join(process.cwd(), "app/static/index.html"), "utf8");
const inlineScript = [...html.matchAll(/<script\b[^>]*>([\s\S]*?)<\/script>/gi)]
  .map(match => match[1])
  .find(script => script.includes("function hasMultipleClauses("));
assert.ok(inlineScript, "requirement helpers must remain available for testing");

const start = inlineScript.indexOf("function hasMultipleClauses(");
const end = inlineScript.indexOf("\nfunction renderRequirements(", start);
assert.ok(start >= 0 && end > start, "requirement helpers must remain available for testing");

const sandbox = {};
vm.runInNewContext(
  inlineScript.slice(start, end) + "\nglobalThis.requirementHelpers = { summarizeRequirement, requirementPairs };",
  sandbox
);
const { summarizeRequirement, requirementPairs } = sandbox.requirementHelpers;

const rosaGermanRequirement =
  "Sehr gute Deutschkenntnisse (Nachweis des Spracherwerbs - Niveau B2, auch wenn die Dissertation auf Englisch verfasst wird)";
assert.equal(
  summarizeRequirement(rosaGermanRequirement),
  "Provide proof of very good German-language skills at B2 level, even if your dissertation is written in English."
);

assert.equal(
  summarizeRequirement("Sehr gute deutsche Sprachkenntnisse"),
  "Have very good German-language skills. The provider does not state a clear level here, so confirm what level they accept."
);
assert.equal(
  summarizeRequirement("Gute Deutschkenntnisse (Niveau B2)"),
  "Have good German-language skills at B2 level."
);


assert.equal(
  summarizeRequirement("gesellschaftspolitisch engagiert sein"),
  "Be actively engaged in social and political issues."
);
assert.equal(
  summarizeRequirement("sich mit den Werten der sozialen Demokratie identifizieren"),
  "Identify with the values of social democracy."
);

const compound =
  "Students of all disciplines may apply, and must study full-time at a state-recognized university.";
assert.equal(summarizeRequirement(compound), compound);
const compoundPairs = requirementPairs("study_level", "Study requirements", compound);
assert.equal(compoundPairs.length, 1, "compound requirements must not be split into partial summaries");
assert.match(compoundPairs[0][1], /all disciplines.*full-time.*state-recognized university/i);


assert.equal(
  summarizeRequirement("Voraussetzung für eine Bewerbung sind erste benotete Leistungsnachweise und gute deutsche Sprachkenntnisse."),
  "Have your first graded academic results and good German-language skills."
);
assert.equal(
  summarizeRequirement("Selbst wenn Sie ein Studium in englischer Sprache absolvieren, müssen Sie mit Ihrer Bewerbung ausreichende deutsche Sprachkenntnisse nachweisen."),
  "You must show sufficient German-language skills in your application, even if your degree programme is taught in English."
);
assert.equal(
  summarizeRequirement("Wir akzeptieren ein Sprachniveau von B2, auch ohne Zertifikat."),
  "The provider accepts German at B2 level, even without a certificate."
);
assert.equal(
  summarizeRequirement("Promotionszulassung an einer staatlichen oder staatlich anerkannten Hochschule in Deutschland"),
  "Have formal admission to doctoral studies at a state or state-recognized higher-education institution in Germany."
);
assert.equal(
  summarizeRequirement("sehr guter Studienabschluss"),
  "Have completed a previous degree with very good results."
);
assert.equal(
  summarizeRequirement("ausgeprägtes gesellschaftliches Engagement im Sinne der Rosa-Luxemburg-Stiftung"),
  "Show strong civic engagement in line with the Rosa-Luxemburg Foundation's mission."
);
assert.equal(
  summarizeRequirement("Keine Vergabe von Promotionsabschlussstipendien"),
  "The foundation does not offer scholarships for the final phase of a doctorate."
);
const untranslatedGerman =
  "This condition is published in German. A verified English summary is not available yet; review the original wording and confirm its meaning with the provider";
assert.equal(
  summarizeRequirement("Anträge müssen bis zum 15. Oktober eingereicht werden."),
  untranslatedGerman + "."
);
assert.equal(
  requirementPairs("eligibility", "Application timing", "Anträge müssen bis zum 15. Oktober eingereicht werden.")[0][1],
  untranslatedGerman
);

const freshnessStart = inlineScript.indexOf("function elapsedAgeLabel(");
const freshnessEnd = inlineScript.indexOf("\nfunction criteriaEvidenceLabel(", freshnessStart);
assert.ok(freshnessStart >= 0 && freshnessEnd > freshnessStart, "source freshness helper must remain available");
const fixedNow = Date.parse("2026-12-01T10:00:00Z");
class FixedDate extends Date {
  static now() { return fixedNow; }
}
const freshnessSandbox = { Date: FixedDate };
vm.runInNewContext(
  inlineScript.slice(freshnessStart, freshnessEnd) +
    "\nglobalThis.freshnessHelpers = { sourceCheckedLabel, elapsedAgeLabel };",
  freshnessSandbox
);
assert.equal(
  freshnessSandbox.freshnessHelpers.sourceCheckedLabel({ last_checked_at: "2026-12-01T09:55:00Z" }),
  "Checked 5 mins ago"
);
assert.equal(
  freshnessSandbox.freshnessHelpers.sourceCheckedLabel({ source_scan_stale: true, source_scan_age_seconds: 3600 }),
  "Last successful scan · 1 hr ago"
);
assert.match(inlineScript, /Extracted source notes/);
assert.ok(inlineScript.includes("criteriaEvidenceLabel(x)"));

const linkStart = inlineScript.indexOf("const safeExternalUrl=");
const linkEnd = inlineScript.indexOf("\nconst externalLink=", linkStart);
assert.ok(linkStart >= 0 && linkEnd > linkStart, "the browser external-link guard must remain available");
const linkSandbox = { URL };
vm.runInNewContext(
  inlineScript.slice(linkStart, linkEnd) + "\nglobalThis.safeExternalUrl = safeExternalUrl;",
  linkSandbox
);
assert.equal(linkSandbox.safeExternalUrl("https://www.example.edu/scholarship"), "https://www.example.edu/scholarship");
assert.equal(linkSandbox.safeExternalUrl("https://www.example.edu:443/apply"), "https://www.example.edu/apply");
for (const unsafeUrl of [
  "http://www.example.edu/apply",
  "https://localhost/admin",
  "https://service.local/admin",
  "https://127.0.0.1/admin",
  "https://[::1]/admin",
  "https://www.example.edu:8443/apply",
  "https://user:password@www.example.edu/apply",
  "//www.example.edu/apply",
  "https://www.example.edu/line" + String.fromCharCode(10) + "break",
]) {
  assert.equal(linkSandbox.safeExternalUrl(unsafeUrl), "", "unsafe URL must be rejected: " + unsafeUrl);
}

const adaptiveStart = inlineScript.indexOf("const adaptiveQuestions = {");
const adaptiveEnd = inlineScript.indexOf("\n};", adaptiveStart);
assert.ok(adaptiveStart >= 0 && adaptiveEnd > adaptiveStart, "adaptive question catalogue must remain available");
const adaptiveSandbox = {};
vm.runInNewContext(
  inlineScript.slice(adaptiveStart, adaptiveEnd + 3) +
    "\nglobalThis.adaptiveQuestions = adaptiveQuestions;",
  adaptiveSandbox
);
const questions = adaptiveSandbox.adaptiveQuestions;
assert.equal(questions.apprenticeship_year[3], 4, "adaptive apprenticeship year must match the API maximum");
assert.deepEqual(
  Array.from(questions.domicile_region[2], item => item[0]),
  [
    "Punjab",
    "Sindh",
    "Khyber Pakhtunkhwa",
    "Balochistan",
    "Islamabad Capital Territory",
    "Azad Jammu and Kashmir",
    "Gilgit-Baltistan",
  ],
  "adaptive domicile choices must match the API's accepted region values"
);
const adaptiveHelpersStart = inlineScript.indexOf("const adaptiveIntegerFields=");
const adaptiveHelpersEnd = inlineScript.indexOf("\nfunction adaptiveRenderQuestion(", adaptiveHelpersStart);
assert.ok(adaptiveHelpersStart >= 0 && adaptiveHelpersEnd > adaptiveHelpersStart, "adaptive input rules must remain testable");
const adaptiveHelpersSandbox = {};
vm.runInNewContext(
  inlineScript.slice(adaptiveHelpersStart, adaptiveHelpersEnd) +
    "\nglobalThis.adaptiveRules = { adaptiveInputStep, adaptiveInputTextLimit };",
  adaptiveHelpersSandbox
);
assert.equal(adaptiveHelpersSandbox.adaptiveRules.adaptiveInputStep("age"), "1");
assert.equal(adaptiveHelpersSandbox.adaptiveRules.adaptiveInputStep("university_qs_rank"), "1");
assert.equal(adaptiveHelpersSandbox.adaptiveRules.adaptiveInputStep("cgpa"), "any");
assert.equal(adaptiveHelpersSandbox.adaptiveRules.adaptiveInputStep("professional_experience_years"), "0.5");
assert.equal(adaptiveHelpersSandbox.adaptiveRules.adaptiveInputTextLimit("residence_country"), 80);
assert.equal(adaptiveHelpersSandbox.adaptiveRules.adaptiveInputTextLimit("education_field"), 120);

const adaptiveMatcherStart = inlineScript.indexOf("const adaptiveMatchers = [");
const adaptiveMatcherEnd = inlineScript.indexOf("\n];", adaptiveMatcherStart) + 3;
const adaptiveFunctionStart = inlineScript.indexOf("function adaptiveNextQuestion(", adaptiveMatcherEnd);
const adaptiveFunctionEnd = inlineScript.indexOf("\nfunction adaptiveNormalize(", adaptiveFunctionStart);
assert.ok(
  adaptiveMatcherStart >= 0 &&
    adaptiveMatcherEnd > adaptiveMatcherStart &&
    adaptiveFunctionStart > adaptiveMatcherEnd &&
    adaptiveFunctionEnd > adaptiveFunctionStart,
  "adaptive follow-up matcher must remain testable"
);
const adaptiveMatchSandbox = {
  adaptiveProfile: {},
  adaptiveHas: () => false,
  adaptiveQuestions: {
    test_score_type: ["Which test score would you like to use?", "options", [["gre", "GRE"], ["hat", "HEC-HAT"]]],
    hat_score: ["What was your HEC-HAT score?", "number", 0, 100],
    gre_score: ["What was your GRE score?", "number", 0, 340],
  },
};
vm.runInNewContext(
  inlineScript.slice(adaptiveMatcherStart, adaptiveMatcherEnd) +
    "\n" +
    inlineScript.slice(adaptiveFunctionStart, adaptiveFunctionEnd) +
    "\nglobalThis.chooseAdaptiveFollowUp = adaptiveNextQuestion;",
  adaptiveMatchSandbox
);
assert.equal(
  adaptiveMatchSandbox.chooseAdaptiveFollowUp([{
    title: "Unclear test-score threshold",
    checks: [{
      status: "unknown",
      explanation: "The source does not state clear GRE and HEC-HAT score thresholds; confirm the accepted alternative with the provider.",
    }],
  }]),
  null,
  "unclear GRE/HEC-HAT thresholds must not trigger a score question"
);
const clearThresholdFollowUp = adaptiveMatchSandbox.chooseAdaptiveFollowUp([{
  title: "Published test-score threshold",
  checks: [{
    status: "unknown",
    explanation: "Add your GRE or HEC-HAT score to check this alternative requirement.",
  }],
}]);
assert.ok(
  clearThresholdFollowUp && ["test_score_type", "hat_score", "gre_score"].includes(clearThresholdFollowUp.key),
  "a clear alternative threshold may still request the relevant test answer"
);

process.stdout.write("Frontend requirement-summary tests passed.\n");
