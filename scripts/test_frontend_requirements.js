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


const kielExperience =
  "If claimed, evidence of special achievements, awards, prizes from the last two years, internships or voluntary service lasting at least two months, current extracurricular or non-academic engagement such as voluntary work in the social, university policy, political or religious field or in associations and clubs";
assert.deepEqual(
  Array.from(requirementPairs("experience", "Experience", kielExperience)[0]),
  ["Experience", "If claimed: awards/achievements (last 2 years), internships or volunteering (2+ months), or current extracurricular engagement.", undefined],
  "experience criteria must preserve the time limits while using a short scan-friendly summary"
);

const kielSoftwareChallenge =
  "Applicants who have successfully participated in a software challenge and who are applying to CAU for computer science must also submit the scholarship certificate from the software challenge as well as a letter of recommendation from a teacher/tutor or the sponsoring association of the software challenge";
const compactDocuments = requirementPairs("documents", "Documents", kielSoftwareChallenge);
assert.equal(compactDocuments[0][0], "Documents");
assert.match(compactDocuments[0][1], /CAU Computer Science/);
assert.ok(compactDocuments[0][1].includes("certificate + teacher/organiser recommendation"));
assert.ok(compactDocuments[0][1].length < 120, "document requirements should be reduced to one readable line");

const kielApplicantType =
  "All prospective students of Kiel University as well as students of all subjects who are already enrolled at Kiel University are eligible to apply";
assert.deepEqual(
  Array.from(requirementPairs("applicant_type", "Applicant type", kielApplicantType)[0]),
  ["Applicant type", "Prospective and currently enrolled Kiel University students (all subjects).", undefined]
);

const kielRepayment =
  "The scholarship must be repaid if it turns out that false information was provided and therefore the requirements for funding were not met, or if another scholarship for gifted students is retrospectively awarded which the scholarship recipient then chooses";
const compactRepayment = requirementPairs("applicant_type", "Applicant type", kielRepayment)[0];
assert.equal(compactRepayment[0], "Repayment", "repayment conditions must not be mislabeled as applicant type");
assert.equal(compactRepayment[2], "Other information", "repayment rules must be separated from entry requirements");
assert.match(compactRepayment[1], /false eligibility information/);
assert.match(compactRepayment[1], /later awarded and chosen/);

const kielStudy =
  "In addition to a first degree, second or supplementary degree programs as well as Master's degree programs are generally eligible for funding";
assert.match(requirementPairs("study_level", "Study", kielStudy)[0][1], /First, second and supplementary degrees/);
assert.match(requirementPairs("study_level", "Study", kielStudy)[0][1], /Master's programmes/);

const kielFaq =
  "Are students with foreign university entrance qualifications also eligible for funding?";
const compactFaq = requirementPairs("applicant_type", "Applicant type", kielFaq)[0];
assert.equal(compactFaq[0], "Applicant type");
assert.match(compactFaq[1], /check the provider FAQ/);
assert.equal(compactFaq[2], "Other information", "unanswered provider FAQ questions must not be shown as mandatory rules");

// Exercise the actual HTML renderer: repeated Software Challenge criteria collapse to one
// concise row, and non-entry conditions appear under the secondary section.
const renderedKielCriteria = [
  { criterion_type: "experience", criterion_label: "Experience", requirement_text: kielExperience, is_mandatory: true, evidence_url: "https://example.edu/rules" },
  { criterion_type: "documents", criterion_label: "Documents", requirement_text: kielSoftwareChallenge, is_mandatory: true, evidence_url: "https://example.edu/rules" },
  { criterion_type: "documents", criterion_label: "Documents", requirement_text: kielSoftwareChallenge.replace(/software challenge/g, "Software Challenge"), is_mandatory: true, evidence_url: "https://example.edu/rules" },
  { criterion_type: "applicant_type", criterion_label: "Applicant type", requirement_text: kielApplicantType, is_mandatory: true, evidence_url: "https://example.edu/rules" },
  { criterion_type: "applicant_type", criterion_label: "Applicant type", requirement_text: kielRepayment, is_mandatory: true, evidence_url: "https://example.edu/rules" },
  { criterion_type: "study_level", criterion_label: "Study", requirement_text: kielStudy, is_mandatory: true, evidence_url: "https://example.edu/rules" },
  { criterion_type: "applicant_type", criterion_label: "Applicant type", requirement_text: kielFaq, is_mandatory: true, evidence_url: "https://example.edu/rules" }
];
const renderSandbox = {
  esc: value => String(value ?? "").replace(/[&<>"']/g, character => ({
    "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
  })[character]),
  eligibilityGlossaryText: value => String(value ?? ""),
  externalLink: () => '<a href="https://example.edu/rules">Official source</a>'
};
const renderStart = inlineScript.indexOf("function hasMultipleClauses(");
const renderStop = inlineScript.indexOf("\nfunction renderRequirementDisclosure(", renderStart);
assert.ok(renderStart >= 0 && renderStop > renderStart, "requirement HTML renderer must remain testable");
vm.runInNewContext(
  inlineScript.slice(renderStart, renderStop) + "\nglobalThis.renderRequirements = renderRequirements;",
  renderSandbox
);
const renderedKielHtml = renderSandbox.renderRequirements(renderedKielCriteria);
assert.equal((renderedKielHtml.match(/class="criterion"/g) || []).length, 6,
  "duplicate Software Challenge requirements must render only once");
assert.equal((renderedKielHtml.match(/Documents:/g) || []).length, 1,
  "duplicate document criteria must be deduplicated after shortening");
assert.ok(renderedKielHtml.includes("<h4>Other information</h4>"), "repayment and unanswered FAQ rules must be grouped as other information");
const mandatoryHtml = renderedKielHtml.split('<section class="requirement-group"><h4>Other information</h4>')[0];
assert.match(mandatoryHtml, /Experience:/);
assert.match(mandatoryHtml, /CAU Computer Science/);
assert.doesNotMatch(mandatoryHtml, /Repayment may be required/);
assert.doesNotMatch(mandatoryHtml, /Foreign university entrance qualifications/);
assert.ok(renderedKielHtml.includes("Applicants who have successfully participated in a software challenge"),
  "the full provider wording must remain in the original-text disclosure");
assert.ok(renderedKielHtml.includes('data-glossary-term="certificate"'),
  "the preserved source wording must keep its clickable certificate explanation");
assert.ok(renderedKielHtml.includes("letter of recommendation from a teacher/tutor"),
  "the provider's stated recommendation-letter source must remain visible");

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
assert.match(inlineScript, /sourceProvenanceBlock\(x\)/, "extra provenance must render inside the detail view");
assert.match(inlineScript, /issueReasonLabel/, "blocked and unavailable source reasons must have explicit labels");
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
const adaptiveFunctionEnd = inlineScript.indexOf("\nfunction adaptiveNormalize(", adaptiveMatcherStart);
assert.ok(
  adaptiveMatcherStart >= 0 && adaptiveFunctionEnd > adaptiveMatcherStart,
  "adaptive follow-up matcher must remain testable"
);
const adaptiveMatchSandbox = {
  adaptiveQuestions: {
    test_score_type: ["Which test score would you like to use?", "options", [["gre", "GRE"], ["hat", "HEC-HAT"]]],
    hat_score: ["What was your HEC-HAT score?", "number", 0, 100],
    gre_score: ["What was your GRE score?", "number", 0, 340],
  },
};
vm.runInNewContext(
  inlineScript.slice(adaptiveMatcherStart, adaptiveFunctionEnd) +
    "\nglobalThis.chooseAdaptiveFollowUp = adaptiveNextQuestion;" +
    "\nglobalThis.adaptiveState = { setProfileAnswers(v){ profileAnswers = v; }, setAdaptiveProfile(v){ adaptiveProfile = v; }, getProfileAnswers(){ return profileAnswers; }, getAdaptiveProfile(){ return adaptiveProfile; }, adaptiveHas, profileAnswerValue, buildMatchPayload };",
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
assert.deepEqual(
  Array.from(questions.hat_category[2], item => item[0]),
  ["HAT-I", "HAT-II", "HAT-III", "HAT-IV"],
  "adaptive HAT categories must match the API's accepted values"
);

// Personal Scholarship Finder alignment: required starter fields, progressive
// disclosure, explicit payload filtering, and adaptive answer separation.
const formOpenTag = html.match(/<form\b[^>]*id="profileForm"[^>]*>/);
const formStart = formOpenTag ? formOpenTag.index : -1;
const formEnd = html.indexOf('</form>', formStart);
assert.ok(formStart >= 0 && formEnd > formStart, "profile finder form must remain present");
const formHtml = html.slice(formStart, formEnd);
const formNames = [...formHtml.matchAll(/name="([^"]+)"/g)].map(match => match[1]);
const requiredCore = ["nationality", "current_education_level", "target_study_level"];
for (const name of requiredCore) {
  const tag = formHtml.match(new RegExp('<[^>]*name="' + name + '"[^>]*>'))?.[0] || "";
  assert.ok(/\brequired\b/.test(tag), name + " must be required upfront");
}
assert.equal(/\brequired\b/.test(formHtml.match(/<[^>]*name="age"[^>]*>/)?.[0] || ""), false, "age must remain optional");
const order = ["nationality", "current_education_level", "target_study_level", "age", "academic_percentage"];
for (let i = 1; i < order.length; i++) {
  assert.ok(
    formHtml.indexOf('name="' + order[i - 1] + '"') < formHtml.indexOf('name="' + order[i] + '"'),
    order[i] + " must appear after " + order[i - 1]
  );
}

const profileStart = inlineScript.indexOf("const PROFILE_ALLOWED_FIELDS = new Set([");
const profileEndMarker = "\nupdateProfileFields();";
const profileEnd = inlineScript.indexOf(profileEndMarker, profileStart);
assert.ok(profileStart >= 0 && profileEnd > profileStart, "profile payload builder must remain testable");

function makeFakeProfileForm(names) {
  const wrappers = [];
  const elements = [];
  const byName = {};
  const makeControl = (name, inWrappers) => {
    const control = {
      name,
      value: "",
      disabled: false,
      tagName: "SELECT",
      addEventListener() {},
    };
    const wrapper = {
      hidden: false,
      querySelector() { return control; },
      querySelectorAll() { return [control]; },
    };
    control.closest = selector => (selector === ".profile-field" ? wrapper : null);
    control.wrapper = wrapper;
    wrapper.control = control;
    elements.push(control);
    Object.defineProperty(elements, name, { value: control, enumerable: true, configurable: true });
    byName[name] = control;
    if (inWrappers) wrappers.push(wrapper);
  };
  for (const name of names) makeControl(name, true);
  makeControl("unsupported_choice", false);
  const profileForm = {
    dataset: {},
    elements,
    querySelector(selector) {
      const match = /^\[name="([^"]+)"\]$/.exec(selector);
      return match ? byName[match[1]] || null : null;
    },
    querySelectorAll(selector) {
      return selector === ".profile-field" ? wrappers : [];
    },
    addEventListener() {},
  };
  return { profileForm, byName, wrappers, elements };
}

const fakeForm = makeFakeProfileForm(formNames);
const profileSandbox = { profileForm: fakeForm.profileForm };
vm.runInNewContext(
  inlineScript.slice(profileStart, profileEnd + profileEndMarker.length) +
    "\nglobalThis.profileHelpers = { updateProfileFields, buildProfilePayload, isFieldReady, PROFILE_ALLOWED_FIELDS };",
  profileSandbox
);
const profileHelpers = profileSandbox.profileHelpers;
const control = name => fakeForm.byName[name];
const isShown = name => !control(name).wrapper.hidden && !control(name).disabled;
const isHiddenDisabled = name => control(name).wrapper.hidden && control(name).disabled;

for (const name of [...requiredCore, "age"]) {
  assert.ok(isShown(name), name + " must be visible and enabled in the starter form");
}
const progressiveFields = [
  "academic_percentage", "cgpa", "education_field",
  "german_language_level", "professional_experience_years", "admission_confirmed",
];
for (const name of [...progressiveFields, "residence_country", "doctoral_admission_confirmed", "current_university_name", "domicile_region"]) {
  assert.ok(isHiddenDisabled(name), name + " must start hidden and disabled");
}

control("current_education_level").value = "intermediate";
profileHelpers.updateProfileFields();
assert.ok(isShown("academic_percentage"), "school-level applicants should see percentage marks");
assert.ok(isHiddenDisabled("cgpa"), "school-level applicants should not see CGPA");
assert.ok(isShown("education_field"), "education field should appear after selecting a level");
assert.equal(fakeForm.profileForm.dataset.profileReady, "true", "profile field sync must complete before optional controls are unhidden");
for (const name of ["german_language_level", "professional_experience_years", "admission_confirmed"]) {
  assert.ok(isHiddenDisabled(name), name + " must wait for all required core answers");
}

control("current_education_level").value = "bachelors";
profileHelpers.updateProfileFields();
assert.ok(isShown("cgpa"), "university-level applicants should see CGPA");
assert.ok(isHiddenDisabled("academic_percentage"), "university-level applicants should not see school marks");
assert.ok(isShown("education_field"), "education field should remain visible for university applicants");

control("nationality").value = "Pakistani";
control("target_study_level").value = "master";
profileHelpers.updateProfileFields();
for (const name of ["german_language_level", "professional_experience_years", "admission_confirmed"]) {
  assert.ok(isShown(name), name + " should appear after required core answers are complete");
}
for (const name of ["residence_country", "doctoral_admission_confirmed", "current_university_name", "domicile_region"]) {
  assert.ok(isHiddenDisabled(name), name + " must stay hidden for adaptive follow-up");
}

control("nationality").value = "  Pakistani  ";
control("current_education_level").value = "bachelors";
control("target_study_level").value = "master";
control("age").value = "22";
control("cgpa").value = "3.5";
control("education_field").value = "  Computer Science  ";
control("german_language_level").value = "B2";
control("professional_experience_years").value = "";
control("admission_confirmed").value = "true";
control("academic_percentage").value = "80";
control("residence_country").value = "Pakistan";
control("unsupported_choice").value = "yes";
profileHelpers.updateProfileFields();
const profilePayload = profileHelpers.buildProfilePayload();
assert.deepEqual(Object.assign({}, profilePayload), {
  nationality: "Pakistani",
  current_education_level: "bachelors",
  target_study_level: "master",
  age: "22",
  cgpa: "3.5",
  education_field: "Computer Science",
  german_language_level: "B2",
  admission_confirmed: "true",
});
for (const key of Object.keys(profilePayload)) {
  assert.ok(profileHelpers.PROFILE_ALLOWED_FIELDS.has(key), "payload key must be allowlisted: " + key);
}
assert.equal("academic_percentage" in profilePayload, false, "hidden percentage marks must be excluded");
assert.equal("residence_country" in profilePayload, false, "hidden specialist fields must be excluded");
assert.equal("professional_experience_years" in profilePayload, false, "empty controls must be excluded");
assert.equal("unsupported_choice" in profilePayload, false, "unsupported controls must be excluded");

// Adaptive answers stay in adaptiveProfile; profileAnswers stays separate until
// buildMatchPayload() merges them for a request.
profileSandbox.adaptiveProfile = {};
profileSandbox.profileAnswers = {};
const separationStart = inlineScript.indexOf("let profileAnswers={};");
const separationEnd = inlineScript.indexOf("\nfunction adaptiveNextQuestion(", separationStart);
assert.ok(separationStart >= 0 && separationEnd > separationStart, "adaptive answer separation must remain testable");
const separationSandbox = {};
vm.runInNewContext(
  inlineScript.slice(separationStart, separationEnd) +
    "\nglobalThis.separation = {" +
    " setProfileAnswers(v){ profileAnswers = v; }," +
    " setAdaptiveProfile(v){ adaptiveProfile = v; }," +
    " getProfileAnswers(){ return profileAnswers; }," +
    " getAdaptiveProfile(){ return adaptiveProfile; }," +
    " adaptiveHas, profileAnswerValue, buildMatchPayload };",
  separationSandbox
);
separationSandbox.separation.setProfileAnswers({
  nationality: "Pakistani",
  current_education_level: "bachelors",
  target_study_level: "master",
});
separationSandbox.separation.setAdaptiveProfile({ age: "22", admission_confirmed: "true" });
const mergedPayload = separationSandbox.separation.buildMatchPayload();
assert.equal(mergedPayload.nationality, "Pakistani");
assert.equal(mergedPayload.age, "22");
assert.equal("age" in separationSandbox.separation.getProfileAnswers(), false, "adaptive answers must not be written into profileAnswers");
assert.equal("nationality" in separationSandbox.separation.getAdaptiveProfile(), false, "profile answers must not be written into adaptiveProfile");
assert.equal(separationSandbox.separation.adaptiveHas("nationality"), true, "adaptiveHas must see base profile answers");
assert.equal(separationSandbox.separation.adaptiveHas("age"), true, "adaptiveHas must see adaptive answers");
assert.equal(separationSandbox.separation.profileAnswerValue("nationality"), "Pakistani");
assert.equal(separationSandbox.separation.profileAnswerValue("age"), "22");
assert.equal(JSON.stringify(separationSandbox.separation.getProfileAnswers()), JSON.stringify({
  nationality: "Pakistani",
  current_education_level: "bachelors",
  target_study_level: "master",
}), "merging must not mutate profileAnswers");
assert.equal(JSON.stringify(separationSandbox.separation.getAdaptiveProfile()), JSON.stringify({ age: "22", admission_confirmed: "true" }), "merging must not mutate adaptiveProfile");

const normalizeStart = inlineScript.indexOf("function adaptiveNormalize(");
const normalizeEnd = inlineScript.indexOf("\nconst adaptiveIntegerFields=", normalizeStart);
assert.ok(normalizeStart >= 0 && normalizeEnd > normalizeStart, "adaptive normalization must remain testable");
const normalizeSandbox = {};
vm.runInNewContext(
  inlineScript.slice(normalizeStart, normalizeEnd) + "\nglobalThis.adaptiveNormalize = adaptiveNormalize;",
  normalizeSandbox
);
const normalized = normalizeSandbox.adaptiveNormalize({ ...mergedPayload, cgpa: "3.5", professional_experience_years: "2" });
assert.equal(normalized.age, 22);
assert.equal(normalized.cgpa, 3.5);
assert.equal(normalized.professional_experience_years, 2);
assert.equal(normalized.admission_confirmed, true);
assert.equal(inlineScript.includes("JSON.stringify(adaptiveNormalize(buildMatchPayload()))"), true, "match requests must send the merged payload");

// Exact allowlist sync with the FastAPI boundary.
const mainPy = fs.readFileSync(path.join(process.cwd(), "app/main.py"), "utf8");
const pythonAllowlist = mainPy.match(/ALLOWED_PROFILE_FIELDS\s*=\s*frozenset\(\{([\s\S]*?)\}\)/);
assert.ok(pythonAllowlist, "app/main.py must declare ALLOWED_PROFILE_FIELDS");
const pythonFields = [...pythonAllowlist[1].matchAll(/"([a-z_]+)"/g)].map(match => match[1]);
const jsAllowlist = inlineScript.match(/const PROFILE_ALLOWED_FIELDS = new Set\(\[([\s\S]*?)\]\);/);
assert.ok(jsAllowlist, "index.html must declare PROFILE_ALLOWED_FIELDS");
const jsFields = [...jsAllowlist[1].matchAll(/"([a-z_]+)"/g)].map(match => match[1]);
assert.equal(new Set(jsFields).size, jsFields.length, "JS allowlist must not contain duplicates");
assert.equal(new Set(pythonFields).size, pythonFields.length, "Python allowlist must not contain duplicates");
assert.deepEqual([...jsFields].sort(), [...pythonFields].sort(), "JS and Python profile allowlists must match exactly");
assert.deepEqual([...profileHelpers.PROFILE_ALLOWED_FIELDS].sort(), [...jsFields].sort(), "runtime JS allowlist must match the declared one");
for (const name of formNames) {
  assert.ok(jsFields.includes(name), "profile form control must be allowlisted: " + name);
}
for (const name of requiredCore) {
  assert.ok(jsFields.includes(name), "required profile field must be allowlisted: " + name);
}

// Footer must not render stray list items above the copyright notice.
const footerMatch = html.match(/<footer\b[\s\S]*?<\/footer>/i);
assert.ok(footerMatch, "page must keep a footer with the copyright notice");
assert.ok(footerMatch[0].includes('© <span id="copyrightYear"></span> ScholarPath AI'), "footer must use a dynamic copyright year");
assert.ok(inlineScript.includes('copyrightYear=$("copyrightYear")'), "footer year element must be initialized");
assert.ok(inlineScript.includes("new Date().getFullYear()"), "footer year must follow the current year");
assert.equal(/<li\b/i.test(footerMatch[0]), false, "footer must not contain list items");
assert.equal(/<ul\b/i.test(footerMatch[0]), false, "footer must not contain lists");
assert.ok(
  inlineScript.includes("map(bullet=>String(bullet??\"\").trim()).filter(Boolean)"),
  "guide bullets must ignore blank entries so no empty list items render"
);

// Key landmarks must appear once in the static DOM, with no duplicate IDs.
for (const [label, pattern] of [
  ["profile form", /id="profileForm"/g],
  ["currency converter", /id="currency-panel"/g],
  ["footer", /<footer\b/g],
  ["hero", /<section class="hero"/g],
  ["coverage banner", /id="discoveryCoverage"/g],
  ["Germany guide", /id="germany-guide"/g],
  ["guide accordion", /id="guideAccordion"/g],
  ["detail overlay", /id="overlay"/g],
]) {
  const matches = html.match(pattern) || [];
  assert.equal(matches.length, 1, label + " must appear exactly once in the static DOM");
}
const allIds = [...html.matchAll(/\bid="([^"]+)"/g)].map(match => match[1]);
assert.equal(new Set(allIds).size, allIds.length, "static DOM must not contain duplicate element IDs");
assert.match(html, /id="statusLegend"/, "page must explain the application and verification status legend");
assert.ok(html.includes("Review pending"), "unreviewed extracted records must be labelled Review pending, not implied to be verified");
assert.ok(html.includes("Official-source snapshot"), "navigation must not claim per-request live discovery");
assert.ok(html.includes("Scholarship listings"), "the first statistic must show the full catalogue size");
assert.ok(inlineScript.includes('$("totalCount").textContent=allScholarships.length.toLocaleString();'), "the headline count must remain independent of search filters");
assert.ok(inlineScript.includes('$("openCount").textContent=allScholarships.filter(x=>x.application_status==="open").length.toLocaleString();'), "the open application count must use the full catalogue");
assert.ok(html.includes("Official websites connected"), "the source statistic must show connected official websites");
assert.ok(inlineScript.includes('$("sourceCount").textContent=activeSourceCount.toLocaleString();'), "the connected website count must come from the source registry");
assert.ok(html.includes("Official pages checked"), "the source coverage statistic must be visible");
assert.ok(inlineScript.includes('$("pageCount").textContent=pagesAttempted?pagesSucceeded.toLocaleString()+" / "+pagesAttempted.toLocaleString():"—";'), "the checked-page count must come from discovery coverage");
assert.ok(html.includes('id="resultCount" role="status" aria-live="polite"'), "filtered results must keep their own live result count");
assert.ok(inlineScript.includes('rows.length+" matching "'), "the results line must remain filter-aware");
assert.equal(inlineScript.includes('details class="scholarship-accordion"'), false, "scholarship cards must not use collapsed accordion disclosure");
assert.ok(
  inlineScript.includes("const cards=rows.map((x,index)=>") && inlineScript.includes("<article class=\"card\""),
  "scholarship entries must render with the restored full card layout"
);
assert.ok(inlineScript.includes('<div class="meta">'), "destination and deadline must render in the card by default");
assert.ok(inlineScript.includes('class="detailbtn"'), "the eligibility action must remain visible in each card");
assert.ok(inlineScript.includes("function eligibilityGlossaryText(value)"), "eligibility terms must pass through the glossary-aware renderer");
assert.ok(inlineScript.includes('class="glossary-term"'), "glossary terms must render as accessible clickable controls");
assert.ok(inlineScript.includes("function updateSavedTracker("), "saved scholarships must support personal application progress");
assert.ok(inlineScript.includes("function validTrackerDate("), "personal target dates must be validated as real calendar dates");
assert.ok(inlineScript.includes("function renderApplicationTracker("), "the saved view must expose an application tracker");
assert.ok(inlineScript.includes("data-match-save="), "students must be able to save directly from eligibility-match results");
assert.ok(inlineScript.includes("Your progress and next step stay in this browser only"), "application tracker storage must be clearly disclosed as browser-local");
assert.ok(html.includes('id="eligibilityTermHelp" class="eligibility-term-help" role="tooltip"'), "the glossary must have a dedicated accessible explanation panel");
assert.match(html, /\.glossary-term:focus-visible/, "glossary terms must have a visible keyboard focus state");

const glossaryStart = inlineScript.indexOf("const ELIGIBILITY_GLOSSARY =");
const glossaryEnd = inlineScript.indexOf("\nfunction requirementKey(", glossaryStart);
assert.ok(glossaryStart >= 0 && glossaryEnd > glossaryStart, "eligibility glossary content must remain independently testable");
const glossarySandbox = {
  esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, character => ({
      "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
    })[character]);
  }
};
vm.runInNewContext(
  inlineScript.slice(glossaryStart, glossaryEnd) +
    "\nglobalThis.eligibilityGlossaryText = eligibilityGlossaryText;",
  glossarySandbox
);
const linkedVocabulary = glossarySandbox.eligibilityGlossaryText(
  "Applicants need a certificate and a current certification."
);
assert.match(linkedVocabulary, /data-glossary-term="certificate"/, "certificate must link to its own definition");
assert.match(linkedVocabulary, /data-glossary-term="certification"/, "certification must link to its own definition");
const safeLinkedVocabulary = glossarySandbox.eligibilityGlossaryText("<script>request()</script> certification");
assert.equal(safeLinkedVocabulary.includes("<script>"), false, "glossary rendering must preserve HTML escaping");
assert.ok(safeLinkedVocabulary.includes("&lt;script&gt;"), "untrusted eligibility text must remain escaped");
assert.ok(html.includes('#profileForm:not([data-profile-ready="true"]) .profile-field:not([data-core-field]){display:none!important}'), "optional finder fields must stay hidden before JavaScript initializes");
assert.ok(html.includes('id="profileForm" data-profile-ready="false"'), "profile form must use an explicit initialization state");
assert.equal((html.match(/<div class="profile-field" data-core-field>/g) || []).length, 4, "only the three required fields and age should show before initialization");
assert.equal(inlineScript.includes('explore.style.display="none"'), false, "matching must not permanently hide the scholarship catalogue");
assert.ok(inlineScript.includes("latest official-source snapshot"), "match results must describe snapshot data rather than claim live retrieval");
assert.ok(inlineScript.includes("Last snapshot:"), "coverage status must display the snapshot timestamp");
assert.match(html, /guideChangeHandler/, "guide renderer must replace its change listener instead of stacking events");

process.stdout.write("Frontend requirement-summary tests passed.\n");
