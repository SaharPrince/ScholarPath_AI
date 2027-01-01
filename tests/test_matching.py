import unittest

from app.matching import evaluate_criterion, match_profile_to_scholarships, match_scholarship
from scripts.live_source_verification import _safe_redirect_target


class ProfileMatchingTests(unittest.TestCase):
    def criterion(self, kind, label, text, mandatory=True):
        return {
            "id": 1, "criterion_type": kind, "criterion_label": label,
            "requirement_text": text, "is_mandatory": mandatory,
            "evidence_url": "https://official.example/eligibility",
        }

    def test_mandatory_flag_requires_a_valid_boolean_or_sqlite_integer(self):
        criterion = self.criterion(
            "selection_criteria",
            "Selection preference",
            "Preference is given to applicants with community involvement.",
        )
        self.assertEqual(evaluate_criterion(criterion, {})["status"], "informational")
        for malformed in ("false", "true", None, 2, []):
            with self.subTest(malformed=malformed):
                criterion["is_mandatory"] = malformed
                self.assertEqual(evaluate_criterion(criterion, {})["status"], "unknown")
        criterion["is_mandatory"] = 0
        self.assertEqual(evaluate_criterion(criterion, {})["status"], "informational")
        criterion["is_mandatory"] = 1
        self.assertEqual(evaluate_criterion(criterion, {})["status"], "informational")

    def test_malformed_mandatory_metadata_cannot_hide_study_level_mismatch(self):
        from app.matching import _target_level_mismatch

        scholarship = {"id": 94, "title": "Doctoral Scholarship"}
        for malformed in ("false", None, 2, []):
            with self.subTest(malformed=malformed):
                criteria = [{
                    "criterion_type": "study_level",
                    "criterion_label": "Academic qualification",
                    "requirement_text": "Applicants must be admitted to a doctoral programme.",
                    "is_mandatory": malformed,
                }]
                # Malformed metadata cannot be trusted to filter a scholarship
                # out of discovery; the criterion remains unknown in evaluation.
                self.assertIsNone(
                    _target_level_mismatch(
                        scholarship, criteria, {"target_study_level": "master"}
                    )
                )

    def test_optional_study_level_preference_does_not_filter_discovery(self):
        from app.matching import _target_level_mismatch

        scholarship = {"id": 95, "title": "Graduate Scholarship"}
        criteria = [{
            "criterion_type": "selection_criteria",
            "criterion_label": "Preferred background",
            "requirement_text": "Preference for doctoral applicants.",
            "is_mandatory": False,
        }]
        self.assertIsNone(
            _target_level_mismatch(
                scholarship, criteria, {"target_study_level": "master"}
            )
        )

    def test_explicit_restricted_target_audience_matches_intended_study_level(self):
        from app.matching import _target_level_mismatch

        scholarship = {"id": 96, "title": "International Research Opportunity"}
        criterion = self.criterion(
            "target_audience",
            "Target audience",
            "The scholarship is available exclusively to doctoral candidates.",
        )
        self.assertEqual(evaluate_criterion(criterion, {})["status"], "unknown")
        self.assertEqual(
            evaluate_criterion(criterion, {"target_study_level": "phd"})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"target_study_level": "master"})["status"],
            "fail",
        )
        self.assertIsNone(
            _target_level_mismatch(
                scholarship, [criterion], {"target_study_level": "phd"}
            )
        )
        self.assertIsNotNone(
            _target_level_mismatch(
                scholarship, [criterion], {"target_study_level": "master"}
            )
        )

    def test_multi_level_restricted_audience_keeps_both_named_routes(self):
        criterion = self.criterion(
            "target_audience",
            "Target audience",
            "The programme is restricted to Master's and doctoral students.",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"target_study_level": "Master's"})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"target_study_level": "PhD"})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"target_study_level": "Bachelor's"})["status"],
            "fail",
        )

    def test_german_exclusive_doctoral_audience_matches_phd_level(self):
        criterion = self.criterion(
            "target_audience",
            "Target audience",
            "Das Stipendium richtet sich ausschließlich an Promovierende.",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"target_study_level": "phd"})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"target_study_level": "master"})["status"],
            "fail",
        )

    def test_reserved_for_and_exclusive_intent_phrases_match_the_study_level(self):
        criteria = [
            self.criterion(
                "target_audience", "Target audience",
                "The programme is intended exclusively for doctoral candidates."
            ),
            self.criterion(
                "target_audience", "Target audience",
                "The award is reserved for PhD students."
            ),
            self.criterion(
                "target_audience", "Target audience",
                "The scholarship is designed only for Master's students."
            ),
        ]
        for criterion in criteria:
            with self.subTest(text=criterion["requirement_text"]):
                self.assertEqual(
                    evaluate_criterion(criterion, {"target_study_level": "phd" if "doctoral" in criterion["requirement_text"].lower() or "phd" in criterion["requirement_text"].lower() else "master"})["status"],
                    "pass",
                )

    def test_non_academic_exclusive_audience_stays_for_manual_review(self):
        from app.matching import _target_level_mismatch

        criterion = self.criterion(
            "target_audience",
            "Target audience",
            "The programme is open only to international students.",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"target_study_level": "phd"})["status"],
            "unknown",
        )
        self.assertIsNone(
            _target_level_mismatch(
                {"id": 97, "title": "International Opportunity"},
                [criterion],
                {"target_study_level": "phd"},
            )
        )

    def test_descriptive_audience_and_optional_audience_do_not_filter(self):
        from app.matching import _target_level_mismatch

        neutral = self.criterion(
            "target_audience",
            "Target audience",
            "The programme is aimed at doctoral candidates.",
            mandatory=False,
        )
        self.assertEqual(
            evaluate_criterion(neutral, {"target_study_level": "master"})["status"],
            "informational",
        )
        self.assertIsNone(
            _target_level_mismatch(
                {"id": 98, "title": "Open Opportunity"},
                [neutral],
                {"target_study_level": "master"},
            )
        )

    def test_stale_source_freshness_is_carried_into_match_result(self):
        scholarship = {
            "id": 81,
            "title": "Stale source opportunity",
            "is_stale": True,
            "stale_age_seconds": 125,
            "application_status": "unknown",
        }
        result = match_scholarship(scholarship, [
            self.criterion("age_limit", "Age limit", "Applicants must be 35 years old or younger.")
        ], {"age": 20})
        self.assertTrue(result["source_scan_stale"])
        self.assertEqual(result["source_scan_age_seconds"], 125)

    def test_out_of_range_profile_numbers_remain_unknown(self):
        cases = [
            (
                self.criterion("age_limit", "Maximum age", "Applicants must be under 35 years old."),
                {"age": -1},
            ),
            (
                self.criterion("age_limit", "Maximum age", "Applicants must be under 35 years old."),
                {"age": 101},
            ),
            (
                self.criterion("residence_duration", "Time in Germany", "Applicants must not have been in Germany for more than 15 months."),
                {"months_in_germany": -1},
            ),
            (
                self.criterion("academic_requirements", "Minimum HAT score", "Minimum score of 60 out of 100 in HAT test."),
                {"hat_score": 101},
            ),
            (
                self.criterion("academic_requirements", "GRE score", "Applicants must have a GRE score of at least 300."),
                {"gre_score": 341},
            ),
            (
                self.criterion("university_rank", "University ranking", "Applicants need admission to a QS top 50 university."),
                {"university_qs_rank": 0, "admission_confirmed": True},
            ),
            (
                self.criterion("academic_requirements", "Years of education", "Applicants need 16 years of education."),
                {"years_of_education": 31},
            ),
            (
                self.criterion("study_timing", "Remaining semesters", "At least 2 semesters remaining are required."),
                {"remaining_semesters_in_program": -1},
            ),
            (
                self.criterion("academic_requirements", "Professional experience", "Applicants need at least 2 years of professional experience."),
                {"professional_experience_years": 61},
            ),
            (
                self.criterion("study_timing", "Months remaining", "At least 6 months remaining in the current study programme are required."),
                {"months_remaining_in_program": 121},
            ),
            (
                self.criterion("study_timing", "Current semester", "Applicants may apply from the second semester onwards."),
                {"current_semester_in_program": 0},
            ),
            (
                self.criterion("study_timing", "Programme duration", "At least half of the standard study period must remain."),
                {"remaining_semesters_in_program": 6, "standard_programme_semesters": 31},
            ),
            (
                self.criterion("study_timing", "Apprenticeship year", "The scholarship is available at the beginning of the first and no later than the beginning of the second year of apprenticeship."),
                {"apprenticeship_year": 6},
            ),
        ]
        for criterion, profile in cases:
            with self.subTest(field=next(iter(profile))):
                self.assertEqual(evaluate_criterion(criterion, profile)["status"], "unknown")

    def test_cgpa_requirement_uses_cgpa_profile_field(self):
        criterion = self.criterion(
            "academic_requirements",
            "Minimum CGPA",
            "Applicants must have a minimum CGPA of 3.0/4.0.",
        )
        self.assertEqual(evaluate_criterion(criterion, {})["status"], "unknown")
        self.assertEqual(evaluate_criterion(criterion, {"cgpa": 3.4})["status"], "pass")
        self.assertEqual(evaluate_criterion(criterion, {"cgpa": 2.8})["status"], "fail")
        self.assertEqual(evaluate_criterion(criterion, {"cgpa": -0.1})["status"], "unknown")
        self.assertEqual(evaluate_criterion(criterion, {"cgpa": 4.1})["status"], "unknown")

    def test_percentage_marks_outside_valid_range_remain_unknown(self):
        criterion = self.criterion(
            "academic_requirements",
            "Minimum marks",
            "Applicants need at least 60% marks.",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"academic_percentage": 101})["status"],
            "unknown",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"academic_percentage": -1})["status"],
            "unknown",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"academic_percentage": 60})["status"],
            "pass",
        )

    def test_invalid_published_percentage_threshold_remains_unknown(self):
        criterion = self.criterion(
            "academic_requirements",
            "Minimum marks",
            "Applicants need at least 101% marks.",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"academic_percentage": 100})["status"],
            "unknown",
        )

    def test_percentage_threshold_accepts_valid_upper_boundary(self):
        criterion = self.criterion(
            "academic_requirements",
            "Minimum marks",
            "Applicants need at least 100% marks.",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"academic_percentage": 100})["status"],
            "pass",
        )

    def test_bachelors_profile_excludes_completed_masters_requirement(self):
        result = evaluate_criterion(
            self.criterion("study_level", "Study level", "Applicants should have completed their Master degree within the last 2 years."),
            {"target_study_level": "bachelors"},
        )
        self.assertEqual(result["status"], "fail")

    def test_bachelors_profile_excludes_phd_program_requirement(self):
        result = evaluate_criterion(
            self.criterion("study_level", "Study level", "International PhD students may apply for a PhD program in Germany."),
            {"target_study_level": "bachelors"},
        )
        self.assertEqual(result["status"], "fail")

    def test_bachelors_profile_excludes_generic_graduate_and_phd_awards(self):
        from app.matching import match_profile_to_scholarships

        rows = [
            {"id": 1, "title": "Tailwind for Talents: Scholarships for Graduates and PhD students"},
            {"id": 2, "title": "Applying for a scholarship"},
        ]
        criteria = {
            1: [{**self.criterion("study_level", "Study level", "Graduate degree completed abroad"), "is_mandatory": True}],
            2: [{**self.criterion("study_level", "Study level", "Graduate degree completed abroad"), "is_mandatory": True}],
        }
        results = match_profile_to_scholarships(
            rows, criteria, {"target_study_level": "Bachelor's / Undergraduate"}
        )
        self.assertEqual(results, [])

    def test_bachelors_profile_excludes_masters_and_phd_only_awards(self):
        from app.matching import match_profile_to_scholarships
        rows = [
            {"id": 1, "title": "Master's Scholarship"},
            {"id": 2, "title": "PhD Scholarship"},
            {"id": 3, "title": "Undergraduate Scholarship"},
            {"id": 4, "title": "General Education Support"},
        ]
        criteria = {
            1: [self.criterion("academic_requirements", "Study level", "For Master's applicants.")],
            2: [self.criterion("academic_requirements", "Study level", "For PhD applicants.")],
            3: [self.criterion("academic_requirements", "Study level", "For undergraduate applicants.")],
            4: [self.criterion("nationality", "Nationality", "Pakistani nationals")],
        }
        results = match_profile_to_scholarships(rows, criteria, {
            "target_study_level": "bachelors", "current_education_level": "intermediate",
            "nationality": "Pakistani",
        })
        self.assertEqual({item["id"] for item in results}, {3, 4})

    def test_intermediate_profile_excludes_university_level_awards(self):
        from app.matching import match_profile_to_scholarships
        rows = [
            {"id": 1, "title": "Bachelor's Scholarship"},
            {"id": 2, "title": "Intermediate Scholarship"},
        ]
        criteria = {
            1: [self.criterion("academic_requirements", "Study level", "For undergraduate applicants.")],
            2: [self.criterion("academic_requirements", "Study level", "For Intermediate applicants.")],
        }
        results = match_profile_to_scholarships(rows, criteria, {"target_study_level": "intermediate"})
        self.assertEqual([item["id"] for item in results], [2])

    def test_multi_level_masters_and_phd_award_remains_for_phd_profile(self):
        from app.matching import match_profile_to_scholarships
        rows = [{"id": 1, "title": "Commonwealth Master's and PhD Scholarship"}]
        criteria = {1: [self.criterion("academic_requirements", "Study level", "For Master's and PhD applicants.")]}
        results = match_profile_to_scholarships(rows, criteria, {"target_study_level": "phd"})
        self.assertEqual(len(results), 1)

    def test_multi_level_masters_and_phd_group_is_a_positive_match_for_both_levels(self):
        criterion = self.criterion(
            "academic_requirements",
            "Study level",
            "For Master's and PhD applicants.",
        )
        for target_level in ("master", "phd"):
            with self.subTest(target_level=target_level):
                result = match_scholarship(
                    {"id": 9103, "title": "Combined postgraduate award"},
                    [criterion],
                    {"target_study_level": target_level},
                )
                self.assertEqual(result["checks"][0]["status"], "pass")
                self.assertEqual(result["match_status"], "likely_eligible")

    def test_multi_level_study_group_does_not_match_an_unlisted_degree_level(self):
        result = evaluate_criterion(
            self.criterion(
                "academic_requirements",
                "Study level",
                "For Master's and PhD applicants.",
            ),
            {"target_study_level": "bachelors"},
        )
        self.assertEqual(result["status"], "fail")
        self.assertIn("Master's", result["explanation"])
        self.assertIn("PhD", result["explanation"])

    def test_multi_level_study_group_requires_a_known_target_level(self):
        result = evaluate_criterion(
            self.criterion(
                "academic_requirements",
                "Study level",
                "For Master's and PhD applicants.",
            ),
            {},
        )
        self.assertEqual(result["status"], "unknown")

    def test_prerequisite_degree_list_is_not_misread_as_the_target_applicant_group(self):
        result = evaluate_criterion(
            self.criterion(
                "academic_requirements",
                "Previous qualification",
                "Applicants must already hold a Master's or PhD degree before applying.",
            ),
            {"target_study_level": "bachelors"},
        )
        self.assertEqual(result["status"], "unknown")

    def test_multi_level_study_scope_still_checks_other_requirements_in_same_text(self):
        criterion = self.criterion(
            "academic_requirements",
            "Study level and academic result",
            "For Master's and PhD applicants. A minimum CGPA of 3.5 is required.",
        )
        below_threshold = evaluate_criterion(
            criterion,
            {"target_study_level": "phd", "cgpa": 3.4},
        )
        above_threshold = evaluate_criterion(
            criterion,
            {"target_study_level": "master", "cgpa": 3.6},
        )
        self.assertEqual(below_threshold["status"], "fail")
        self.assertEqual(above_threshold["status"], "pass")

    def test_pakistani_nationality_passes(self):
        result = evaluate_criterion(
            self.criterion("nationality", "Nationality", "Pakistani/AJK nationals"),
            {"nationality": "Pakistani"},
        )
        self.assertEqual(result["status"], "pass")


    def test_punjab_domicile_requirement_passes(self):
        c = self.criterion("nationality", "Domicile", "Applicant must have Punjab domicile.")
        self.assertEqual(evaluate_criterion(c, {"domicile_region": "Punjab"})["status"], "pass")

    def test_wrong_domicile_region_fails(self):
        c = self.criterion("nationality", "Domicile", "Applicant must have Punjab domicile.")
        self.assertEqual(evaluate_criterion(c, {"domicile_region": "Sindh"})["status"], "fail")

    def test_missing_domicile_region_needs_information(self):
        c = self.criterion("nationality", "Domicile", "Applicant must have Punjab domicile.")
        self.assertEqual(evaluate_criterion(c, {})["status"], "unknown")

    def test_wrong_nationality_fails(self):
        result = evaluate_criterion(
            self.criterion("nationality", "Nationality", "Pakistani/AJK nationals"),
            {"nationality": "Canadian"},
        )
        self.assertEqual(result["status"], "fail")

    def test_missing_nationality_needs_information(self):
        result = evaluate_criterion(
            self.criterion("nationality", "Nationality", "Pakistani/AJK nationals"), {}
        )
        self.assertEqual(result["status"], "unknown")

    def test_no_upper_age_limit_is_informational(self):
        result = evaluate_criterion(
            self.criterion("age_limit", "Age limit", "There is no upper age limit for this scholarship."),
            {"age": 55},
        )
        self.assertEqual(result["status"], "informational")

    def test_maximum_age_is_checked(self):
        c = self.criterion("age_limit", "Maximum age", "35 Years in all other cases")
        other_applicant = {"regular_government_employee": False, "public_university_faculty": False, "approved_rd_researcher": False}
        self.assertEqual(evaluate_criterion(c, {"age": 34, **other_applicant})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"age": 36, **other_applicant})["status"], "fail")

    def test_hat_score_is_checked(self):
        c = self.criterion("academic_requirements", "Minimum HAT score", "Minimum score of 60 out of 100 in HAT test.")
        self.assertEqual(evaluate_criterion(c, {"hat_score": 65})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"hat_score": 55})["status"], "fail")

    def test_missing_hat_score_needs_information(self):
        c = self.criterion("academic_requirements", "Minimum HAT score", "Minimum score of 60 out of 100 in HAT test.")
        self.assertEqual(evaluate_criterion(c, {})["status"], "unknown")

    def test_other_scholarship_exclusion(self):
        c = self.criterion("ineligibility", "Other scholarship", "Must not be availing any other Scholarship.")
        self.assertEqual(evaluate_criterion(c, {"receiving_other_scholarship": True})["status"], "fail")
        self.assertEqual(evaluate_criterion(c, {"receiving_other_scholarship": False})["status"], "pass")

    def test_informational_criteria_do_not_block_eligibility(self):
        scholarship = {"id": 7, "title": "Test", "status": "unverified", "application_status": "open"}
        criteria = [self.criterion("selection_process", "Selection", "Final selection is by donor.", False)]
        result = match_scholarship(scholarship, criteria, {})
        self.assertEqual(result["match_status"], "needs_more_information")

    def test_application_documents_are_informational_not_eligibility_gates(self):
        scholarship = {"id": 7, "title": "Test", "status": "unverified", "application_status": "open"}
        criteria = [self.criterion("required_documents", "Documents", "Submit transcript.", False)]
        result = match_scholarship(scholarship, criteria, {})
        self.assertEqual(result["match_status"], "needs_more_information")
        self.assertEqual(result["checks"][0]["status"], "informational")
        self.assertEqual(result["checks"][-1]["criterion_label"], "Eligibility criteria unavailable")
        self.assertEqual(result["checks"][-1]["status"], "unknown")

    def test_failed_mandatory_criterion_marks_not_eligible(self):
        scholarship = {"id": 7, "title": "Test", "status": "unverified", "application_status": "open"}
        criteria = [self.criterion("nationality", "Nationality", "Pakistani/AJK nationals")]
        result = match_scholarship(scholarship, criteria, {"nationality": "Canadian"})
        self.assertEqual(result["match_status"], "not_eligible")

    def test_unhandled_rules_are_not_assumed_passed(self):
        result = evaluate_criterion(
            self.criterion("academic_requirements", "Research proposal", "Must submit a research proposal."),
            {},
        )
        self.assertEqual(result["status"], "unknown")

    def test_gre_or_hat_alternative_accepts_either_test(self):
        c = self.criterion("academic_requirements", "GRE or HAT", "GRE score 300 and above/HEC-HAT score 60% and above")
        self.assertEqual(evaluate_criterion(c, {"hat_score": 65})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"gre_score": 305})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"hat_score": 50, "gre_score": 280})["status"], "fail")

    def test_gre_or_hat_alternative_uses_the_published_thresholds(self):
        c = self.criterion(
            "academic_requirements",
            "GRE or HEC-HAT",
            "GRE score 310 and above/HEC-HAT score 70% and above",
        )
        self.assertEqual(evaluate_criterion(c, {"gre_score": 305})["status"], "fail")
        self.assertEqual(evaluate_criterion(c, {"hat_score": 65})["status"], "fail")
        self.assertEqual(evaluate_criterion(c, {"gre_score": 315})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"hat_score": 75})["status"], "pass")

    def test_gre_or_hat_alternative_with_unparseable_thresholds_stays_unknown(self):
        c = self.criterion(
            "academic_requirements",
            "GRE or HEC-HAT",
            "GRE or HEC-HAT may be accepted; contact the provider for the required scores.",
        )
        result = evaluate_criterion(c, {})
        self.assertEqual(result["status"], "unknown")
        self.assertIn("thresholds", result["explanation"])

    def test_selected_hat_score_cannot_be_satisfied_by_an_unselected_gre_score(self):
        c = self.criterion(
            "academic_requirements",
            "GRE or HEC-HAT",
            "GRE score 310 and above/HEC-HAT score 70% and above",
        )
        result = evaluate_criterion(c, {
            "test_score_type": "hat",
            "hat_score": 65,
            "gre_score": 320,
        })
        self.assertEqual(result["status"], "fail")
        self.assertIn("selected HEC-HAT", result["explanation"])

    def test_selected_gre_score_cannot_be_satisfied_by_an_unselected_hat_score(self):
        c = self.criterion(
            "academic_requirements",
            "GRE or HEC-HAT",
            "GRE score 310 and above/HEC-HAT score 70% and above",
        )
        result = evaluate_criterion(c, {
            "test_score_type": "gre",
            "gre_score": 305,
            "hat_score": 80,
        })
        self.assertEqual(result["status"], "fail")
        self.assertIn("selected GRE", result["explanation"])

    def test_selected_test_without_its_score_remains_unknown(self):
        c = self.criterion(
            "academic_requirements",
            "GRE or HEC-HAT",
            "GRE score 310 and above/HEC-HAT score 70% and above",
        )
        for selected_test in ("gre", "hat"):
            with self.subTest(selected_test=selected_test):
                result = evaluate_criterion(c, {"test_score_type": selected_test})
                self.assertEqual(result["status"], "unknown")

    def test_category_i_and_ii_are_alternative_routes(self):
        scholarship = {"id": 7, "title": "Test", "status": "unverified", "application_status": "open"}
        criteria = [
            self.criterion("category_i_eligibility", "Category I", "Secured admission in top 50 QS World Ranked US University."),
            self.criterion("category_ii_eligibility", "Category II", "Secured admission in any top 51-100 QS World Ranked US University."),
        ]
        result = match_scholarship(scholarship, criteria, {"university_qs_rank": 42, "admission_confirmed": True})
        self.assertEqual(result["match_status"], "likely_eligible")
        self.assertEqual(result["checks_failed"], 0)


    def test_category_pass_resolves_unknown_alternative_route(self):
        scholarship = {"id": 7, "title": "Test", "status": "unverified", "application_status": "open"}
        criteria = [
            self.criterion("category_i_eligibility", "Category I", "Secured admission in top 50 QS World Ranked US University."),
            self.criterion("category_ii_eligibility", "Category II", "Secured admission in any top 51-100 QS World Ranked US University."),
        ]
        result = match_scholarship(scholarship, criteria, {"university_qs_rank": 42, "admission_confirmed": True})
        self.assertEqual(result["match_status"], "likely_eligible")
        self.assertEqual(result["checks_unknown"], 0)
        self.assertEqual(result["checks"][1]["status"], "informational")

    def test_category_pass_resolves_failed_alternative_route(self):
        scholarship = {"id": 7, "title": "Test", "status": "unverified", "application_status": "open"}
        criteria = [
            self.criterion("category_i_eligibility", "Category I", "Secured admission in top 50 QS World Ranked US University."),
            self.criterion("category_ii_eligibility", "Category II", "Secured admission in any top 51-100 QS World Ranked US University."),
        ]
        result = match_scholarship(scholarship, criteria, {"university_qs_rank": 42, "admission_confirmed": True})
        self.assertEqual(result["match_status"], "likely_eligible")
        self.assertEqual(result["checks_failed"], 0)
        self.assertEqual(result["checks"][1]["status"], "informational")

    def test_germany_residence_and_enrolment_conditions_are_matched_conservatively(self):
        residence = self.criterion("eligibility", "Residence duration", "Applicants must not have been in Germany for more than 15 months.")
        self.assertEqual(evaluate_criterion(residence, {})["status"], "unknown")
        self.assertEqual(evaluate_criterion(residence, {"months_in_germany": 12})["status"], "pass")
        self.assertEqual(evaluate_criterion(residence, {"months_in_germany": 16})["status"], "fail")

        enrolled = self.criterion("eligibility", "Current study", "Applicants must already be studying in Germany.")
        self.assertEqual(evaluate_criterion(enrolled, {})["status"], "unknown")
        self.assertEqual(evaluate_criterion(enrolled, {"currently_enrolled_in_germany": True})["status"], "pass")
        self.assertEqual(evaluate_criterion(enrolled, {"currently_enrolled_in_germany": False})["status"], "fail")

    def test_kaad_residence_permit_and_remaining_programme_conditions(self):
        permit = self.criterion("eligibility", "Residence permit", "Hold a residence permit for study purposes.")
        self.assertEqual(evaluate_criterion(permit, {})["status"], "unknown")
        self.assertEqual(evaluate_criterion(permit, {"german_residence_permit": "study"})["status"], "pass")
        self.assertEqual(evaluate_criterion(permit, {"german_residence_permit": "other"})["status"], "fail")

        remaining = self.criterion("eligibility", "Programme duration", "Have at least six months remaining in your programme.")
        self.assertEqual(evaluate_criterion(remaining, {"months_remaining_in_program": 8})["status"], "pass")
        self.assertEqual(evaluate_criterion(remaining, {"months_remaining_in_program": 4})["status"], "fail")

    def test_kaad_combined_enrolment_and_six_months_rule_checks_both_conditions(self):
        criterion = self.criterion(
            "eligibility",
            "Current study and remaining duration",
            "You are already studying in Germany and have at least six months remaining in your programme.",
        )
        self.assertEqual(evaluate_criterion(criterion, {})["status"], "unknown")
        self.assertEqual(
            evaluate_criterion(criterion, {"currently_enrolled_in_germany": False, "months_remaining_in_program": 8})["status"],
            "fail",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"currently_enrolled_in_germany": True})["status"],
            "unknown",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"currently_enrolled_in_germany": True, "months_remaining_in_program": 5})["status"],
            "fail",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"currently_enrolled_in_germany": True, "months_remaining_in_program": 6})["status"],
            "pass",
        )


    def test_tu_berlin_current_student_route_checks_university_and_two_semesters(self):
        criterion = self.criterion(
            "category_i_eligibility",
            "Current TU Berlin students",
            "Regularly enrolled Bachelor's and Master's students already enrolled at TU Berlin at the beginning of the upcoming winter-semester funding period must still have at least two semesters remaining within the standard period of study.",
        )
        self.assertEqual(evaluate_criterion(criterion, {})["status"], "unknown")
        base = {
            "current_university_name": "TU Berlin",
            "currently_enrolled_at_current_university": True,
        }
        self.assertEqual(evaluate_criterion(criterion, base)["status"], "unknown")
        self.assertEqual(
            evaluate_criterion(criterion, {**base, "remaining_semesters_in_program": 1})["status"],
            "fail",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {**base, "remaining_semesters_in_program": 2})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {
                **base, "remaining_semesters_in_program": 2, "current_university_name": "University of Kiel"
            })["status"],
            "fail",
        )

    def test_tu_berlin_prospective_student_route_uses_application_not_enrolment(self):
        criterion = self.criterion(
            "category_ii_eligibility",
            "Prospective TU Berlin students",
            "Prospective students who have applied to begin their studies at TU Berlin in the upcoming winter semester may apply; TU Berlin verifies enrolment in the degree programme before awarding the scholarship.",
        )
        self.assertEqual(evaluate_criterion(criterion, {})["status"], "unknown")
        self.assertEqual(
            evaluate_criterion(criterion, {"applied_to_current_university": True})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"applied_to_current_university": False})["status"],
            "fail",
        )

    def test_tu_berlin_current_and_prospective_routes_are_alternatives(self):
        from app.matching import match_scholarship
        current = self.criterion(
            "category_i_eligibility", "Current students",
            "Already enrolled at TU Berlin with at least two semesters remaining."
        )
        prospective = self.criterion(
            "category_ii_eligibility", "Prospective students",
            "Have applied to begin studies at TU Berlin in the upcoming winter semester."
        )
        result = match_scholarship(
            {"id": 77, "title": "TU Berlin Deutschlandstipendium"},
            [current, prospective],
            {"applied_to_current_university": True},
        )
        self.assertEqual(result["match_status"], "likely_eligible")
        self.assertEqual(result["checks"][0]["status"], "informational")
        self.assertEqual(result["checks"][1]["status"], "pass")

    def test_financial_challenges_remain_manual_provider_review(self):
        examples = (
            ("Financial circumstances", "Applicants must be facing financial challenges during their studies."),
            ("German financial need", "Applicants must demonstrate finanzielle Bedürftigkeit."),
            ("German family income", "Applicants must disclose their Familieneinkommen."),
        )
        for label, requirement in examples:
            with self.subTest(label=label):
                criterion = self.criterion("eligibility", label, requirement)
                result = evaluate_criterion(criterion, {})
                self.assertEqual(result["status"], "unknown")
                self.assertIn("does not ask for income", result["explanation"])

    def test_two_remaining_semesters_rule_is_matched_exactly(self):
        criterion = self.criterion(
            "eligibility",
            "Remaining study duration",
            "You must still have two remaining semesters before you complete your studies.",
        )
        self.assertEqual(evaluate_criterion(criterion, {})["status"], "unknown")
        self.assertEqual(
            evaluate_criterion(criterion, {"remaining_semesters_in_program": 2})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"remaining_semesters_in_program": 3})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"remaining_semesters_in_program": 1})["status"],
            "fail",
        )

    def test_four_remaining_semesters_rule_is_matched_exactly(self):
        criterion = self.criterion(
            "eligibility",
            "Remaining standard study duration",
            "At the time of application, you must have at least four semesters of standard study duration remaining.",
        )
        self.assertEqual(evaluate_criterion(criterion, {})["status"], "unknown")
        self.assertEqual(
            evaluate_criterion(criterion, {"remaining_semesters_in_program": 4})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"remaining_semesters_in_program": 5})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"remaining_semesters_in_program": 3})["status"],
            "fail",
        )

    def test_apprenticeship_specific_conditions_are_matched(self):
        year = self.criterion("eligibility", "Training year", "Be at the beginning of the first and no later than the beginning of the second Ausbildungsjahr.")
        self.assertEqual(evaluate_criterion(year, {"apprenticeship_year": 1})["status"], "pass")
        self.assertEqual(evaluate_criterion(year, {"apprenticeship_year": 2})["status"], "unknown")
        self.assertEqual(
            evaluate_criterion(year, {"apprenticeship_year": 2, "apprenticeship_second_year_stage": "beginning"})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(year, {"apprenticeship_year": 2, "apprenticeship_second_year_stage": "later"})["status"],
            "fail",
        )
        self.assertEqual(evaluate_criterion(year, {"apprenticeship_year": 3})["status"], "fail")
        recognized = self.criterion("eligibility", "Recognized occupation", "Learn a staatlich anerkannten Ausbildungsberuf.")
        self.assertEqual(evaluate_criterion(recognized, {"recognized_apprenticeship": True})["status"], "pass")
        contract = self.criterion("eligibility", "Training contract", "Have an Ausbildungsvertrag or written confirmation of a training place.")
        self.assertEqual(evaluate_criterion(contract, {"has_training_contract": False})["status"], "fail")

    def test_rosa_apprenticeship_age_exception_is_not_an_automatic_rejection(self):
        age = self.criterion(
            "age_limit",
            "Age",
            "Du bist jünger als 45 Jahre. Manchmal gibt es Ausnahmen, zum Beispiel bei einer Zweitausbildung.",
        )
        self.assertEqual(evaluate_criterion(age, {"age": 40})["status"], "pass")
        self.assertEqual(evaluate_criterion(age, {"age": 46})["status"], "unknown")

    def test_apprenticeship_recognition_accepts_bbig_and_state_regulated_wording(self):
        for wording in (
            "Eine Ausbildung nach BBiG oder HwO absolvieren.",
            "Eine bundesgesetzlich geregelte Fachausbildung im Gesundheitswesen absolvieren.",
            "An equivalent state-regulated vocational occupation absolvieren.",
        ):
            with self.subTest(wording=wording):
                c = self.criterion("eligibility", "Recognised training", wording)
                self.assertEqual(
                    evaluate_criterion(c, {"recognized_apprenticeship": True})["status"],
                    "pass",
                )

    def test_political_engagement_is_not_requested_in_profile(self):
        c = self.criterion("eligibility", "Engagement", "Applicants demonstrate social or political engagement.")
        self.assertEqual(evaluate_criterion(c, {})["status"], "unknown")

    def test_no_structured_criteria_never_means_eligible(self):
        scholarship = {"id": 7, "title": "Test", "status": "unverified", "application_status": "open"}
        result = match_scholarship(scholarship, [], {})
        self.assertEqual(result["match_status"], "needs_more_information")

    def test_public_sector_age_branches_wait_for_employment_answer(self):
        higher = self.criterion("age_limit", "Public-sector maximum age", "40 Years in case of regular Government Employees/regular Faculty members of Public Sector Universities")
        general = self.criterion("age_limit", "Other applicants maximum age", "35 Years in all other cases")
        self.assertEqual(evaluate_criterion(higher, {"age": 38})["status"], "unknown")
        self.assertEqual(evaluate_criterion(general, {"age": 38})["status"], "unknown")
        self.assertEqual(evaluate_criterion(higher, {"age": 38, "regular_government_employee": True})["status"], "pass")
        self.assertEqual(evaluate_criterion(general, {"age": 38, "regular_government_employee": True})["status"], "informational")
        self.assertEqual(evaluate_criterion(general, {"age": 38, "regular_government_employee": False, "public_university_faculty": False, "approved_rd_researcher": False})["status"], "fail")

    def test_higher_degree_rules_require_selected_study_level(self):
        c = self.criterion("academic_requirements", "Master's degree requirement", "For Master scholarship, an applicant must hold a first division in 16 years Bachelors degree.")
        self.assertEqual(evaluate_criterion(c, {"years_of_education": 16, "latest_degree_division": "first"})["status"], "unknown")
        self.assertEqual(evaluate_criterion(c, {"target_study_level": "phd", "years_of_education": 16})["status"], "informational")
        self.assertEqual(evaluate_criterion(c, {"target_study_level": "bachelors"})["status"], "fail")


    def test_matric_student_meets_matric_requirement(self):
        c = self.criterion("academic_requirements", "Matric qualification", "Applicant must have passed Matric / SSC.")
        self.assertEqual(evaluate_criterion(c, {"current_education_level": "matric"})["status"], "pass")

    def test_matric_student_does_not_meet_intermediate_completed_requirement(self):
        c = self.criterion("academic_requirements", "Intermediate qualification", "Applicant must have completed Intermediate / HSSC.")
        self.assertEqual(evaluate_criterion(c, {"current_education_level": "matric"})["status"], "fail")

    def test_intermediate_student_meets_matric_requirement(self):
        c = self.criterion("academic_requirements", "Matric qualification", "Applicant must have passed Matriculation.")
        self.assertEqual(evaluate_criterion(c, {"current_education_level": "intermediate"})["status"], "pass")

    def test_school_student_marks_threshold_is_checked(self):
        c = self.criterion("academic_requirements", "Minimum marks", "At least 60% marks in Matric are required.")
        self.assertEqual(evaluate_criterion(c, {"current_education_level": "matric", "academic_percentage": 75})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"current_education_level": "matric", "academic_percentage": 55})["status"], "fail")
        self.assertEqual(evaluate_criterion(c, {"current_education_level": "matric"})["status"], "unknown")

    def test_school_student_target_level_is_not_confused_with_current_level(self):
        c = self.criterion("academic_requirements", "Intermediate admission", "Scholarship for admission to Intermediate.")
        self.assertEqual(evaluate_criterion(c, {"current_education_level": "matric", "target_study_level": "intermediate"})["status"], "unknown")

    def test_gpa_is_not_assumed_equivalent_to_first_division(self):
        c = self.criterion("academic_requirements", "Academic record", "Must have first division in latest degree.")
        self.assertEqual(evaluate_criterion(c, {"latest_degree_division": "other"})["status"], "unknown")

    def test_hat_category_is_checked(self):
        c = self.criterion("academic_requirements", "Accepted HAT categories", "Only HAT categories (HAT-I, II, III and IV) are acceptable.")
        self.assertEqual(evaluate_criterion(c, {"hat_category": "HAT-II"})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"hat_category": "Other"})["status"], "fail")

    def test_minimum_age_is_not_misread_as_maximum(self):
        c = self.criterion("age_limit", "Minimum age", "Minimum age 18 years")
        self.assertEqual(evaluate_criterion(c, {"age": 20})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"age": 17})["status"], "fail")

    def test_age_range_is_checked_as_a_range(self):
        c = self.criterion("age_limit", "Age range", "Applicants must be 18 to 35 years old")
        self.assertEqual(evaluate_criterion(c, {"age": 25})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"age": 36})["status"], "fail")

    def test_strict_under_age_limit_excludes_exact_boundary(self):
        english = self.criterion("age_limit", "Age", "Applicants must be younger than 45 years.")
        german = self.criterion("age_limit", "Alter", "Bewerber müssen jünger als 45 Jahre sein.")
        for criterion in (english, german):
            self.assertEqual(evaluate_criterion(criterion, {"age": 44})["status"], "pass")
            self.assertEqual(evaluate_criterion(criterion, {"age": 45})["status"], "fail")


    def test_age_over_35_explicitly_allowed_by_provider_is_not_failure(self):
        c = self.criterion(
            "age_limit",
            "Age",
            "I am older than 35. Can I apply for a scholarship for the doctorate? Yes.",
        )
        result = evaluate_criterion(c, {"age": 42})
        self.assertEqual(result["status"], "informational")
        self.assertIn("explicitly allows applicants above the stated age", result["explanation"])

    def test_villigst_requires_doctoral_admission_not_university_enrolment(self):
        admission = self.criterion(
            "doctoral_admission", "Admission to doctoral studies",
            "Applicants must provide evidence of admission (authorisation) to do a doctorate.",
        )
        self.assertEqual(evaluate_criterion(admission, {})["status"], "unknown")
        self.assertEqual(evaluate_criterion(admission, {"doctoral_admission_confirmed": True})["status"], "pass")
        self.assertEqual(evaluate_criterion(admission, {"doctoral_admission_confirmed": False})["status"], "fail")

        not_enrolled = self.criterion(
            "application_requirements", "Doctoral enrolment clarification",
            "Applicants do not have to be enrolled at the university during the doctorate.",
            mandatory=False,
        )
        self.assertEqual(evaluate_criterion(not_enrolled, {})["status"], "informational")

    def test_villigst_final_phase_is_a_real_exclusion_and_unknown_is_not_failed(self):
        criterion = self.criterion(
            "doctoral_project_stage", "Doctoral project stage",
            "Applicants whose doctoral project is already in its final phase cannot be considered.",
        )
        self.assertEqual(evaluate_criterion(criterion, {})["status"], "unknown")
        self.assertEqual(evaluate_criterion(criterion, {"doctoral_project_final_phase": False})["status"], "pass")
        self.assertEqual(evaluate_criterion(criterion, {"doctoral_project_final_phase": True})["status"], "fail")

    def test_age_over_45_with_special_application_is_not_automatic_failure(self):
        c = self.criterion(
            "age_limit",
            "Age",
            "Applicants who are older than 45 must also enclose a special application.",
        )
        result = evaluate_criterion(c, {"age": 52})
        self.assertEqual(result["status"], "informational")
        self.assertIn("not an automatic age-based rejection", result["explanation"])

    def test_malformed_profile_text_values_remain_unknown_without_crashing(self):
        cases = [
            (
                self.criterion("eligibility", "Residence duration", "Applicants must not have been in Germany for more than 15 months, unless prior study or study preparation applies."),
                {"months_in_germany": 16, "residence_duration_exception": {"unexpected": "object"}},
            ),
            (
                self.criterion("eligibility", "Residence permit", "Hold a residence permit for study purposes."),
                {"german_residence_permit": ["study"]},
            ),
            (
                self.criterion("eligibility", "Application timing", "Apply before the beginning of the first semester."),
                {"first_semester_timing": {"stage": "not_started"}},
            ),
            (
                self.criterion("academic_requirements", "Study level", "For Master's applicants."),
                {"target_study_level": ["master"]},
            ),
            (
                self.criterion("nationality", "Nationality", "Pakistani nationals"),
                {"nationality": {"country": "Pakistan"}},
            ),
            (
                self.criterion("language_requirements", "German language", "German language level B2 required."),
                {"german_language_level": {"level": "B2"}},
            ),
            (
                self.criterion("academic_requirements", "Completed degree", "Applicants must have completed a Bachelor's degree."),
                {"current_education_level": ["bachelors"]},
            ),
            (
                self.criterion("academic_requirements", "HAT category", "Accepted HAT categories HAT-I, HAT-II, HAT-III or HAT-IV."),
                {"hat_category": {"category": "HAT-I"}},
            ),
            (
                self.criterion("academic_requirements", "Degree division", "Applicants must have a first division."),
                {"latest_degree_division": ["first"]},
            ),
        ]
        for criterion, profile in cases:
            with self.subTest(criterion=criterion["criterion_label"]):
                self.assertEqual(evaluate_criterion(criterion, profile)["status"], "unknown")

    def test_malformed_criterion_text_is_preserved_as_unknown(self):
        criterion = {
            "criterion_type": [],
            "criterion_label": {"unexpected": "object"},
            "requirement_text": ["not", "text"],
            "is_mandatory": True,
        }
        self.assertEqual(evaluate_criterion(criterion, {})["status"], "unknown")



    def test_results_rank_current_rounds_before_closed_rounds(self):
        rows = [
            {"id": 1, "title": "Closed award", "application_status": "closed", "status": "unverified"},
            {"id": 2, "title": "Unknown award", "application_status": "unknown", "status": "unverified"},
            {"id": 3, "title": "Upcoming award", "application_status": "upcoming", "status": "unverified"},
            {"id": 4, "title": "Open award", "application_status": "open", "status": "unverified"},
            {"id": 5, "title": "Discontinued award", "application_status": "discontinued", "status": "unverified"},
        ]
        results = match_profile_to_scholarships(
            rows,
            {row["id"]: [] for row in rows},
            {"target_study_level": "master"},
        )
        self.assertEqual(
            [item["id"] for item in results],
            [4, 3, 2, 1, 5],
        )

    def test_results_rank_verified_source_before_unverified_at_same_status(self):
        rows = [
            {"id": 1, "title": "Unverified award", "application_status": "open", "status": "unverified"},
            {"id": 2, "title": "Verified award", "application_status": "open", "status": "verified"},
        ]
        results = match_profile_to_scholarships(
            rows,
            {row["id"]: [] for row in rows},
            {"target_study_level": "master"},
        )
        self.assertEqual([item["id"] for item in results], [2, 1])



    def test_closed_opportunities_remain_visible_with_closed_status(self):
        rows = [
            {"id": 11, "title": "Closed award", "application_status": "closed", "status": "unverified"},
        ]
        results = match_profile_to_scholarships(
            rows,
            {11: []},
            {"target_study_level": "master"},
        )
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["application_status"], "closed")
        self.assertEqual(results[0]["verification_status"], "unverified")

    def test_missing_application_status_is_unknown_not_open(self):
        rows = [
            {"id": 12, "title": "Unclassified award", "status": "unverified"},
            {"id": 13, "title": "Open award", "application_status": "open", "status": "unverified"},
        ]
        results = match_profile_to_scholarships(
            rows,
            {12: [], 13: []},
            {"target_study_level": "master"},
        )
        self.assertEqual([item["id"] for item in results], [13, 12])
        self.assertEqual(results[1]["application_status"], "unknown")

    def test_missing_deadline_ranks_after_dated_opportunity_with_same_status(self):
        rows = [
            {"id": 14, "title": "Undated award", "application_status": "open", "status": "unverified"},
            {"id": 15, "title": "Dated award", "application_status": "open", "deadline_date": "2027-03-01", "status": "unverified"},
        ]
        results = match_profile_to_scholarships(
            rows,
            {14: [], 15: []},
            {"target_study_level": "master"},
        )
        self.assertEqual([item["id"] for item in results], [15, 14])




class GermanScholarshipMatchingTests(unittest.TestCase):
    def criterion(self, kind, label, text, mandatory=True):
        return {
            "id": 99, "criterion_type": kind, "criterion_label": label,
            "requirement_text": text, "is_mandatory": mandatory,
            "evidence_url": "https://official.example/eligibility",
        }

    def test_oskar_karl_forster_second_semester_rule_exempts_masters(self):
        criterion = self.criterion(
            "study_level",
            "Minimum study semester",
            "Applicants in non-Master's programmes must be enrolled from the second semester onwards; the second-semester restriction does not apply to Master's students.",
        )
        self.assertEqual(evaluate_criterion(criterion, {})["status"], "unknown")
        self.assertEqual(
            evaluate_criterion(criterion, {"target_study_level": "bachelors", "current_semester_in_program": 1})["status"],
            "fail",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"target_study_level": "bachelors", "current_semester_in_program": 2})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"current_semester_in_program": 2})["status"],
            "unknown",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"target_study_level": "master"})["status"],
            "pass",
        )

    def test_heinrich_boll_masters_part_time_rule_does_not_reject_phd_applicants(self):
        criterion = self.criterion(
            "study_level",
            "Master's study format",
            "For Master's applicants, part-time degree programmes are not eligible for funding.",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"target_study_level": "master"})["status"],
            "fail",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"target_study_level": "phd"})["status"],
            "informational",
        )

    def test_german_b2_language_requirement_uses_profile_level(self):
        c = self.criterion("language_requirements", "German language", "German language skills of at least level B2.")
        self.assertEqual(evaluate_criterion(c, {"german_language_level": "B2"})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"german_language_level": "B1"})["status"], "fail")
        self.assertEqual(evaluate_criterion(c, {})["status"], "unknown")

    def test_english_language_requirement_is_not_compared_to_german_level(self):
        criterion = self.criterion(
            "language_requirements",
            "English language",
            "Applicants must demonstrate English language proficiency of at least B2.",
        )
        result = evaluate_criterion(criterion, {"german_language_level": "C2"})
        self.assertEqual(result["status"], "unknown")
        self.assertIn("language-specific evidence", result["explanation"])

    def test_conditional_german_cefr_thresholds_remain_unknown(self):
        criterion = self.criterion(
            "language_requirements",
            "German language",
            "German language skills of at least level B1 (or at least A2 in case of English-language degree programmes).",
        )
        for level in ("A2", "B1", "C2"):
            with self.subTest(level=level):
                result = evaluate_criterion(
                    criterion,
                    {"german_language_level": level},
                )
                self.assertEqual(result["status"], "unknown")
                self.assertIn("multiple German proficiency levels", result["explanation"])

    def test_unspecified_cefr_requirement_does_not_assume_german(self):
        criterion = self.criterion(
            "language_requirements",
            "Language",
            "Applicants must demonstrate language proficiency at level B2.",
        )
        result = evaluate_criterion(criterion, {"german_language_level": "C2"})
        self.assertEqual(result["status"], "unknown")
        self.assertIn("not an explicitly identifiable German-proficiency rule", result["explanation"])

    def test_written_experience_thresholds_are_parsed_without_false_passes(self):
        criterion = self.criterion(
            "academic_requirements",
            "Professional experience",
            "Applicants must have at least two years' professional experience.",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"professional_experience_years": 1})["status"],
            "fail",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"professional_experience_years": 2})["status"],
            "pass",
        )

    def test_post_degree_experience_is_not_confused_with_total_experience(self):
        criterion = self.criterion(
            "academic_requirements",
            "Professional experience",
            "Applicants must hold a university degree and have at least two years of related professional experience after the first degree (bachelor).",
        )
        # Total experience cannot prove how much was accumulated after graduation.
        result = evaluate_criterion(criterion, {
            "current_education_level": "bachelors",
            "professional_experience_years": 10,
        })
        self.assertEqual(result["status"], "unknown")
        self.assertIn("after your first university degree", result["explanation"])

        self.assertEqual(
            evaluate_criterion(criterion, {
                "current_education_level": "bachelors",
                "professional_experience_after_degree_years": 1.5,
            })["status"],
            "fail",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {
                "current_education_level": "bachelors",
                "professional_experience_after_degree_years": 2,
            })["status"],
            "pass",
        )

    def test_university_degree_and_experience_are_checked_separately(self):
        c = self.criterion("study_level", "Study requirements", "have a university degree and professional experience in your home country")
        self.assertEqual(evaluate_criterion(c, {
            "current_education_level": "bachelors",
            "professional_experience_years": 2,
        })["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {
            "current_education_level": "intermediate",
            "professional_experience_years": 2,
        })["status"], "fail")
        self.assertEqual(evaluate_criterion(c, {
            "current_education_level": "bachelors",
        })["status"], "unknown")

    def test_invalid_numeric_residence_values_remain_unknown(self):
        c = self.criterion(
            "eligibility", "Residence duration",
            "Applicants must not have been in Germany for more than 15 months.",
        )
        for invalid_value in (True, False, float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=invalid_value):
                result = evaluate_criterion(c, {"months_in_germany": invalid_value})
                self.assertEqual(result["status"], "unknown")

    def test_boolean_requirements_reject_string_and_numeric_lookalikes(self):
        criterion = self.criterion(
            "doctoral_admission", "Doctoral admission",
            "Applicants must have formal admission to doctoral studies.",
        )
        for invalid_value in ("false", "true", 0, 1, "0", "1"):
            with self.subTest(value=invalid_value):
                result = evaluate_criterion(
                    criterion, {"doctoral_admission_confirmed": invalid_value}
                )
                self.assertEqual(result["status"], "unknown")

    def test_boolean_false_is_not_confused_with_missing(self):
        criterion = self.criterion(
            "doctoral_admission", "Doctoral admission",
            "Applicants must have formal admission to doctoral studies.",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"doctoral_admission_confirmed": False})["status"],
            "fail",
        )
        self.assertEqual(
            evaluate_criterion(criterion, {"doctoral_admission_confirmed": True})["status"],
            "pass",
        )

    def test_financial_need_is_not_inferred_or_requested(self):
        examples = [
            ("Financial need", "Applicants must demonstrate financial need."),
            ("Low income", "The award is reserved for low-income applicants."),
            ("Income assessment", "Applicants are selected through a means-tested assessment."),
            ("Proof of indigence", "Eligibility also depends on sufficient proof of indigence."),
        ]
        for label, requirement in examples:
            with self.subTest(label=label):
                result = evaluate_criterion(self.criterion("eligibility", label, requirement), {})
                self.assertEqual(result["status"], "unknown")
                self.assertIn("does not ask for income", result["explanation"])

    def test_sensitive_personal_conditions_are_left_for_private_provider_review(self):
        examples = [
            ("Disability", "Applicants with a disability may apply."),
            ("Health condition", "Applicants with a chronic medical condition may apply."),
            ("Religion", "Applicants must belong to the Protestant denomination."),
            ("Religious identity", "Jewish applicants may apply."),
            ("Ethnicity", "Applicants must belong to the specified ethnic group."),
            ("Caste", "Applicants from the specified caste may apply."),
            ("Church membership", "Applicants must be members of a church."),
            ("Refugee status", "Applicants must have refugee status."),
            ("Asylum status", "Applicants must have asylum status."),
            ("Gender", "This scholarship is for women applicants."),
            ("Gender", "This scholarship is for male applicants."),
            ("Political activity", "Applicants must be active members of a political party."),
            ("Care responsibilities", "Applicants caring for minor children are eligible."),
            ("German denomination", "Applicants must belong to a recognised Konfession."),
            ("German faith community", "Applicants must be members of a Glaubensgemeinschaft."),
            ("German political party", "Applicants must be a Parteimitglied."),
            ("Gender identity", "Applicants must disclose their Geschlechtsidentität."),
            ("Sexual orientation", "Applicants must disclose their sexual orientation."),
            ("Intersex status", "Applicants must disclose whether they are intergeschlechtlich."),
            ("German religious affiliation", "Applicants must disclose their Religionszugehörigkeit."),
            ("German church membership", "Applicants must provide proof of Kirchenmitgliedschaft."),
            ("German political affiliation", "Applicants must disclose Parteizugehörigkeit."),
            ("German political beliefs", "Applicants must disclose their politische Überzeugung."),
            ("German caregiving", "Applicants with Betreuungspflichten may apply."),
            ("German single parent status", "Alleinerziehende applicants may apply."),
            ("German gender identity", "Applicants must disclose their geschlechtliche Identität."),
        ]
        for label, requirement in examples:
            with self.subTest(label=label):
                result = evaluate_criterion(self.criterion("eligibility", label, requirement), {})
                self.assertEqual(result["status"], "unknown")
                self.assertIn("does not ask you to disclose", result["explanation"])

    def test_named_university_enrolment_requires_name_and_confirmation(self):
        c = self.criterion("eligibility", "Enrolment", "Applicants must be currently enrolled at the University of Würzburg.")
        self.assertEqual(evaluate_criterion(c, {})["status"], "unknown")
        self.assertEqual(evaluate_criterion(c, {"current_university_name": "University of Würzburg"})["status"], "unknown")
        self.assertEqual(evaluate_criterion(c, {
            "current_university_name": "University of Würzburg",
            "currently_enrolled_at_current_university": True,
        })["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {
            "current_university_name": "TU Berlin",
            "currently_enrolled_at_current_university": True,
        })["status"], "fail")
        self.assertEqual(evaluate_criterion(c, {
            "current_university_name": "University of Würzburg",
            "currently_enrolled_at_current_university": False,
        })["status"], "fail")

    def test_university_name_without_enrolment_confirmation_remains_unknown(self):
        c = self.criterion("institution_eligibility", "TU Berlin students", "International students enrolled at TU Berlin.")
        self.assertEqual(evaluate_criterion(c, {
            "current_university_name": "TU Berlin",
        })["status"], "unknown")

    def test_german_university_alias_matches_accented_official_name(self):
        c = self.criterion(
            "eligibility",
            "Enrolment",
            "Applicants must be currently enrolled at the University of Würzburg.",
        )
        result = evaluate_criterion(c, {
            "current_university_name": "Julius-Maximilians-Universität Würzburg",
            "currently_enrolled_at_current_university": True,
        })
        self.assertEqual(result["status"], "pass")

    def test_german_university_transliteration_matches_ue_spelling(self):
        c = self.criterion(
            "eligibility",
            "Enrolment",
            "Applicants must be currently enrolled at the University of Würzburg.",
        )
        result = evaluate_criterion(c, {
            "current_university_name": "University of Wuerzburg",
            "currently_enrolled_at_current_university": True,
        })
        self.assertEqual(result["status"], "pass")

    def test_similarly_named_university_is_not_accepted_by_substring(self):
        c = self.criterion(
            "eligibility",
            "Enrolment",
            "Applicants must be currently enrolled at the University of Oxford.",
        )
        result = evaluate_criterion(c, {
            "current_university_name": "Oxford Brookes University",
            "currently_enrolled_at_current_university": True,
        })
        self.assertEqual(result["status"], "fail")

    def test_preferred_language_is_not_a_mandatory_match_failure(self):
        c = self.criterion("language_requirements", "Language", "German language skills are preferred.", mandatory=False)
        self.assertEqual(evaluate_criterion(c, {})["status"], "informational")


    def test_unspecified_german_proficiency_remains_unknown(self):
        c = self.criterion("language_requirements", "German language", "Applicants must have good German language skills.")
        self.assertEqual(evaluate_criterion(c, {"german_language_level": "A1"})["status"], "unknown")
        self.assertEqual(evaluate_criterion(c, {"german_language_level": "C1"})["status"], "unknown")


    def test_fes_bachelor_application_window_checks_both_semester_conditions(self):
        c = self.criterion(
            "eligibility",
            "Application timing",
            "Applications are accepted after the first semester and until three semesters before the end of the standard study period.",
        )
        self.assertEqual(evaluate_criterion(c, {})["status"], "unknown")
        self.assertEqual(
            evaluate_criterion(c, {"current_semester_in_program": 2, "remaining_semesters_in_program": 3})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(c, {"current_semester_in_program": 1, "remaining_semesters_in_program": 4})["status"],
            "fail",
        )
        self.assertEqual(
            evaluate_criterion(c, {"current_semester_in_program": 3, "remaining_semesters_in_program": 2})["status"],
            "fail",
        )

    def test_fes_master_application_is_limited_to_before_or_beginning_of_first_semester(self):
        c = self.criterion(
            "study_level",
            "Master application timing",
            "Apply before or at the beginning of the first semester of the Master's programme.",
        )
        self.assertEqual(evaluate_criterion(c, {})["status"], "unknown")
        self.assertEqual(evaluate_criterion(c, {"first_semester_timing": "not_started"})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"first_semester_timing": "at_beginning"})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"first_semester_timing": "after_beginning"})["status"], "fail")
        self.assertEqual(evaluate_criterion(c, {"first_semester_timing": "later_semester"})["status"], "fail")

    def test_fes_medical_student_window_is_after_fourth_through_sixth_semester(self):
        c = self.criterion(
            "eligibility",
            "Medical study application timing",
            "Medical students may apply after the fourth semester until the end of the sixth semester.",
        )
        self.assertEqual(evaluate_criterion(c, {"current_semester_in_program": 5})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"current_semester_in_program": 4})["status"], "fail")
        self.assertEqual(evaluate_criterion(c, {"current_semester_in_program": 7})["status"], "fail")
        self.assertEqual(evaluate_criterion(c, {})["status"], "unknown")

    def test_rosa_luxemburg_half_standard_duration_rule(self):
        c = self.criterion(
            "eligibility",
            "Remaining study duration",
            "At least half of the standard study period must remain at the start of funding.",
        )
        self.assertEqual(evaluate_criterion(c, {})["status"], "unknown")
        self.assertEqual(
            evaluate_criterion(c, {"remaining_semesters_in_program": 3, "standard_programme_semesters": 6})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(c, {"remaining_semesters_in_program": 2, "standard_programme_semesters": 6})["status"],
            "fail",
        )

    def test_rosa_luxemburg_15_month_rule_respects_published_exceptions(self):
        c = self.criterion(
            "eligibility",
            "Residence duration",
            "You must not have been in Germany for more than 15 months unless you have already studied in Germany or are preparing for university studies.",
        )
        self.assertEqual(evaluate_criterion(c, {"months_in_germany": 18})["status"], "unknown")
        self.assertEqual(
            evaluate_criterion(c, {"months_in_germany": 18, "residence_duration_exception": "prior_study"})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(c, {"months_in_germany": 18, "residence_duration_exception": "study_preparation"})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(c, {"months_in_germany": 18, "residence_duration_exception": "none"})["status"],
            "fail",
        )

    def test_rosa_luxemburg_international_study_requires_completed_bachelors(self):
        c = self.criterion(
            "study_level",
            "Academic qualification",
            "Proof of a completed Bachelor's degree is required.",
        )
        self.assertEqual(
            evaluate_criterion(c, {"current_education_level": "bachelors"})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(c, {"current_education_level": "intermediate"})["status"],
            "fail",
        )

    def test_explicit_excluded_study_level_is_not_mistaken_for_eligible(self):
        c = self.criterion(
            "study_level",
            "Excluded study levels",
            "Bachelor's programmes are not eligible for this international scholarship.",
        )
        self.assertEqual(evaluate_criterion(c, {"target_study_level": "bachelors"})["status"], "fail")
        self.assertEqual(evaluate_criterion(c, {"target_study_level": "master"})["status"], "informational")

    def test_fes_german_bachelor_timing_wording_is_supported(self):
        c = self.criterion(
            "eligibility",
            "Bewerbungszeitpunkt",
            "Bewerbung nach dem ersten Semester und bis drei Semester vor Ende der Regelstudienzeit.",
        )
        self.assertEqual(
            evaluate_criterion(c, {"current_semester_in_program": 2, "remaining_semesters_in_program": 3})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(c, {"current_semester_in_program": 1, "remaining_semesters_in_program": 4})["status"],
            "fail",
        )

    def test_fes_german_master_timing_wording_is_supported(self):
        c = self.criterion(
            "study_level",
            "Bewerbungszeitpunkt",
            "Bewerbung vor oder zu Beginn des ersten Hochschulsemesters.",
        )
        self.assertEqual(evaluate_criterion(c, {"first_semester_timing": "not_started"})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"first_semester_timing": "at_beginning"})["status"], "pass")
        self.assertEqual(evaluate_criterion(c, {"first_semester_timing": "after_beginning"})["status"], "fail")
        self.assertEqual(evaluate_criterion(c, {"first_semester_timing": "later_semester"})["status"], "fail")

    def test_rosa_german_four_semester_threshold_is_supported(self):
        c = self.criterion(
            "eligibility",
            "Förderzeitraum",
            "Zum Förderbeginn müssen noch mindestens 4 Semester der Regelstudienzeit verbleiben.",
        )
        self.assertEqual(
            evaluate_criterion(c, {"remaining_semesters_in_program": 4})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(c, {"remaining_semesters_in_program": 3})["status"],
            "fail",
        )

    def test_rosa_german_residence_exception_is_supported(self):
        c = self.criterion(
            "eligibility",
            "Aufenthaltsdauer",
            "Sie dürfen sich zum Zeitpunkt der Bewerbung nicht länger als 15 Monate in Deutschland aufhalten. Ausnahme: Sie haben bereits in Deutschland studiert oder sich gezielt auf das Studium vorbereitet.",
        )
        self.assertEqual(
            evaluate_criterion(c, {"months_in_germany": 18, "residence_duration_exception": "prior_study"})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(c, {"months_in_germany": 18, "residence_duration_exception": "none"})["status"],
            "fail",
        )

    def test_doctoral_admission_is_checked_even_when_extracted_as_study_level(self):
        c = self.criterion(
            "study_level",
            "Promotionszulassung",
            "Ausländische Promovierende müssen an einer deutschen Hochschule zur Promotion zugelassen sein.",
        )
        self.assertEqual(evaluate_criterion(c, {})["status"], "unknown")
        self.assertEqual(
            evaluate_criterion(c, {"doctoral_admission_confirmed": True})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(c, {"doctoral_admission_confirmed": False})["status"],
            "fail",
        )

    def test_political_alignment_is_not_requested_or_inferred(self):
        c = self.criterion(
            "eligibility",
            "Values",
            "Applicants must identify with the values of social democracy.",
        )
        result = evaluate_criterion(c, {})
        self.assertEqual(result["status"], "unknown")
        self.assertIn("does not ask you to disclose", result["explanation"])

class GermanStudyLevelFilteringTests(unittest.TestCase):
    def criterion(self, kind, label, text, mandatory=True):
        return {
            "id": 99, "criterion_type": kind, "criterion_label": label,
            "requirement_text": text, "is_mandatory": mandatory,
            "evidence_url": "https://official.example/eligibility",
        }

    def test_master_profile_excludes_german_doctoral_scholarship(self):
        from app.matching import match_profile_to_scholarships
        rows = [{"id": 91, "title": "Promotionsstipendium"}]
        criteria = {91: [self.criterion("study_level", "Academic qualification", "Promotionszulassung an einer deutschen Hochschule erforderlich.")]}
        self.assertEqual(match_profile_to_scholarships(rows, criteria, {"target_study_level": "master"}), [])

    def test_master_profile_excludes_apprenticeship_scholarship(self):
        from app.matching import match_profile_to_scholarships
        rows = [{"id": 92, "title": "Stipendium für Auszubildende"}]
        criteria = {92: [self.criterion("eligibility", "Applicant type", "Applicants must have an Ausbildungsvertrag.")]}
        self.assertEqual(match_profile_to_scholarships(rows, criteria, {"target_study_level": "master"}), [])

    def test_vocational_training_profile_keeps_apprenticeship_award(self):
        from app.matching import match_profile_to_scholarships
        rows = [{"id": 93, "title": "Stipendium für Auszubildende"}]
        criteria = {93: [self.criterion("eligibility", "Applicant type", "Applicants must have an Ausbildungsvertrag.")]}
        results = match_profile_to_scholarships(rows, criteria, {"target_study_level": "vocational_training"})
        self.assertEqual([item["id"] for item in results], [93])


    def test_master_profile_excludes_hyphenated_german_doctoral_award(self):
        from app.matching import match_profile_to_scholarships
        rows = [{"id": 94, "title": "Promotions-förderung"}]
        criteria = {94: [self.criterion("study_level", "Academic qualification", "Promotionsstipendium für Doktorandinnen.")]}
        self.assertEqual(match_profile_to_scholarships(rows, criteria, {"target_study_level": "master"}), [])


class SafeOfficialRedirectTests(unittest.TestCase):
    def test_relative_redirect_stays_on_official_https_host(self):
        self.assertEqual(
            _safe_redirect_target(
                "https://scholarship.example/apply",
                "/eligibility",
                "scholarship.example",
            ),
            "https://scholarship.example/eligibility",
        )

    def test_cross_host_redirect_is_rejected(self):
        with self.assertRaises(ValueError):
            _safe_redirect_target(
                "https://official.example/start",
                "https://attacker.example/collect",
                "official.example",
            )

    def test_http_downgrade_redirect_is_rejected(self):
        with self.assertRaises(ValueError):
            _safe_redirect_target(
                "https://official.example/start",
                "http://official.example/redirected",
                "official.example",
            )

    def test_redirect_with_embedded_credentials_is_rejected(self):
        with self.assertRaises(ValueError):
            _safe_redirect_target(
                "https://official.example/start",
                "https://user:password@official.example/private",
                "official.example",
            )


class DomicileRegionAliasBoundaryTests(unittest.TestCase):
    def criterion(self, requirement):
        return {
            "criterion_type": "nationality",
            "criterion_label": "Domicile",
            "requirement_text": requirement,
            "is_mandatory": True,
        }

    def test_short_region_codes_require_token_boundaries(self):
        from app.matching import _contains_region_alias

        self.assertTrue(_contains_region_alias("Applicants from GB may apply", ("gb",)))
        self.assertTrue(_contains_region_alias("Applicants from K.P. may apply", ("k.p.",)))
        self.assertTrue(_contains_region_alias("Applicants from AJK may apply", ("ajk",)))
        self.assertFalse(_contains_region_alias("Applicants from GBA may apply", ("gb",)))
        self.assertFalse(_contains_region_alias("Applicants from XAJK may apply", ("ajk",)))

    def test_gilgit_baltistan_abbreviation_is_not_matched_inside_longer_code(self):
        accepted = evaluate_criterion(
            self.criterion("Applicants must hold domicile in GB."),
            {"nationality": "Pakistani", "domicile_region": "Gilgit-Baltistan"},
        )
        ambiguous = evaluate_criterion(
            self.criterion("Applicants must hold domicile in GBA."),
            {"nationality": "Pakistani", "domicile_region": "Gilgit-Baltistan"},
        )
        self.assertEqual(accepted["status"], "pass")
        self.assertEqual(ambiguous["status"], "unknown")

    def test_kpk_and_dotted_kp_aliases_are_recognized_as_complete_tokens(self):
        for wording in (
            "Applicants must have domicile in KPK.",
            "Applicants must have domicile in K.P.",
        ):
            with self.subTest(wording=wording):
                result = evaluate_criterion(
                    self.criterion(wording),
                    {"nationality": "Pakistani", "domicile_region": "Khyber Pakhtunkhwa"},
                )
                self.assertEqual(result["status"], "pass")

    def test_multiple_explicit_domicile_regions_remain_unknown(self):
        result = evaluate_criterion(
            self.criterion("Applicants must have domicile in Punjab or Sindh."),
            {"nationality": "Pakistani", "domicile_region": "Punjab"},
        )
        self.assertEqual(result["status"], "unknown")




class CatalogueLinkTrustBoundaryTests(unittest.TestCase):
    def test_only_absolute_public_https_links_are_exposed(self):
        from app.matching import _safe_public_https_url

        accepted = (
            "https://www.example.edu/scholarship",
            "https://example.edu:443/apply",
        )
        rejected = (
            "http://example.edu/apply",
            "javascript:alert(1)",
            "data:text/html,hello",
            "https://user:pass@example.edu/apply",
            "https://example.edu:8443/apply",
            "https://localhost/apply",
            "https://router.localhost/apply",
            "https://service.local/apply",
            "https://db.internal/apply",
            "https://127.0.0.1/apply",
            "https://[::1]/apply",
            "//example.edu/apply",
            "https://example.edu/line\nbreak",
            r"https://trusted.example\\@evil.example/path",
            "https://example.edu/" + ("x" * 2050),
            None,
            {"url": "https://example.edu"},
        )
        for value in accepted:
            with self.subTest(value=value):
                self.assertEqual(_safe_public_https_url(value), value)
        for value in rejected:
            with self.subTest(value=value):
                self.assertIsNone(_safe_public_https_url(value))

    def test_match_result_does_not_expose_unsafe_catalogue_or_evidence_links(self):
        scholarship = {
            "id": 9001,
            "title": "Link Boundary Scholarship",
            "source_url": "https://user:pass@example.edu/source",
            "application_url": "javascript:alert(1)",
        }
        criteria = [{
            "id": 1,
            "criterion_type": "eligibility",
            "criterion_label": "Eligibility",
            "requirement_text": "A requirement that needs manual review.",
            "is_mandatory": True,
            "evidence_url": "http://example.edu/criteria",
        }]

        result = match_scholarship(scholarship, criteria, {})

        self.assertIsNone(result["source_url"])
        self.assertIsNone(result["application_url"])
        self.assertIsNone(result["checks"][0]["evidence_url"])
        self.assertEqual(result["match_status"], "needs_more_information")

    def test_valid_catalogue_links_are_preserved(self):
        scholarship = {
            "id": 9002,
            "title": "Valid Link Scholarship",
            "source_url": "https://www.example.edu/source",
            "application_url": "https://apply.example.edu/form",
        }
        result = match_scholarship(scholarship, [], {})
        self.assertEqual(result["source_url"], scholarship["source_url"])
        self.assertEqual(result["application_url"], scholarship["application_url"])
        self.assertEqual(
            result["checks"][0]["evidence_url"],
            scholarship["source_url"],
        )


class MatchProvenanceTests(unittest.TestCase):
    def test_match_results_preserve_only_safe_source_evidence_and_report_link_coverage(self):
        scholarship = {
            "id": 9101,
            "title": "Evidence Coverage Scholarship",
            "source_url": "https://provider.example/scholarship",
            "last_checked_at": "2026-12-01T09:55:00+00:00",
            "evidence": [
                {
                    "field_name": "funding_summary",
                    "evidence_text": "Monthly funding is available to selected students.",
                    "evidence_url": "https://provider.example/funding",
                },
                {
                    "field_name": "deadline_text",
                    "evidence_text": "Applications close on 15 December.",
                    "evidence_url": "http://provider.example/deadline",
                },
                {
                    "field_name": "ignored",
                    "evidence_text": {"unexpected": "object"},
                    "evidence_url": "javascript:alert(1)",
                },
            ],
        }
        criteria = [
            {
                "id": 1,
                "criterion_type": "eligibility",
                "criterion_label": "Nationality",
                "requirement_text": "International applicants may apply.",
                "is_mandatory": True,
                "evidence_url": "https://provider.example/eligibility",
            },
            {
                "id": 2,
                "criterion_type": "eligibility",
                "criterion_label": "Language",
                "requirement_text": "Applicants must meet the language requirement.",
                "is_mandatory": True,
                "evidence_url": "http://provider.example/language",
            },
        ]

        result = match_scholarship(scholarship, criteria, {})

        self.assertEqual(result["last_checked_at"], scholarship["last_checked_at"])
        self.assertEqual(result["criteria_evidence_status"], "partial")
        self.assertEqual(result["criteria_evidence_linked_count"], 1)
        self.assertEqual(result["criteria_evidence_total_count"], 2)
        self.assertEqual(len(result["source_evidence"]), 2)
        self.assertEqual(
            result["source_evidence"][0]["evidence_url"],
            "https://provider.example/funding",
        )
        self.assertIsNone(result["source_evidence"][1]["evidence_url"])
        self.assertNotIn("ignored", [item["field_name"] for item in result["source_evidence"]])

    def test_match_without_structured_criteria_marks_evidence_unavailable(self):
        result = match_scholarship(
            {"id": 9102, "title": "No Criteria Scholarship"},
            [],
            {},
        )
        self.assertEqual(result["criteria_evidence_status"], "unavailable")
        self.assertEqual(result["criteria_evidence_linked_count"], 0)
        self.assertEqual(result["criteria_evidence_total_count"], 0)
        self.assertEqual(result["source_evidence"], [])


class AmbiguousAcademicThresholdTests(unittest.TestCase):
    def criterion(self, text, label="Academic result"):
        return {
            "criterion_type": "academic_requirements",
            "criterion_label": label,
            "requirement_text": text,
            "is_mandatory": True,
        }

    def test_different_marks_thresholds_for_applicant_groups_remain_unknown(self):
        criterion = self.criterion(
            "Minimum 60% marks for Bachelor's applicants and minimum 70% marks for Master's applicants."
        )
        for percentage in (60, 65, 70, 95):
            with self.subTest(percentage=percentage):
                result = evaluate_criterion(
                    criterion,
                    {"academic_percentage": percentage, "target_study_level": "master"},
                )
                self.assertEqual(result["status"], "unknown")
                self.assertIn("more than one percentage threshold", result["explanation"])

    def test_different_cgpa_thresholds_or_scales_remain_unknown(self):
        criterion = self.criterion(
            "Minimum CGPA of 3.0/4.0 for Master's applicants and minimum CGPA of 3.5/4.0 for PhD applicants.",
            label="CGPA requirement",
        )
        result = evaluate_criterion(
            criterion,
            {"cgpa": 3.4, "target_study_level": "phd"},
        )
        self.assertEqual(result["status"], "unknown")
        self.assertIn("more than one CGPA threshold", result["explanation"])

    def test_percentage_upper_bound_is_not_misread_as_a_minimum_only(self):
        result = evaluate_criterion(
            self.criterion("At least 60% marks are required, but not more than 80%."),
            {"academic_percentage": 90},
        )
        self.assertEqual(result["status"], "unknown")
        self.assertIn("upper percentage", result["explanation"])

    def test_maximum_cgpa_is_not_misread_as_a_minimum_requirement(self):
        result = evaluate_criterion(
            self.criterion(
                "Maximum CGPA of 3.5/4.0 is accepted.",
                label="CGPA requirement",
            ),
            {"cgpa": 3.0},
        )
        self.assertEqual(result["status"], "unknown")
        self.assertIn("upper CGPA", result["explanation"])

    def test_cgpa_range_is_not_reduced_to_its_first_number(self):
        result = evaluate_criterion(
            self.criterion(
                "CGPA must be between 3.0 and 3.7 on a 4.0 scale.",
                label="CGPA requirement",
            ),
            {"cgpa": 3.5},
        )
        self.assertEqual(result["status"], "unknown")

    def test_repeated_identical_academic_thresholds_remain_comparable(self):
        marks = self.criterion(
            "Minimum 60% marks are required. A minimum of 60% is also required in the final certificate."
        )
        cgpa = self.criterion(
            "Minimum CGPA of 3.0/4.0 is required; the minimum CGPA is 3.0/4.0."
        )
        self.assertEqual(
            evaluate_criterion(marks, {"academic_percentage": 65})["status"],
            "pass",
        )
        self.assertEqual(
            evaluate_criterion(cgpa, {"cgpa": 3.2})["status"],
            "pass",
        )


class AmbiguousAgeThresholdTests(unittest.TestCase):
    def criterion(self, requirement):
        return {
            "criterion_type": "age_limit",
            "criterion_label": "Age limit",
            "requirement_text": requirement,
            "is_mandatory": True,
        }

    def test_multiple_age_thresholds_do_not_select_the_smallest_automatically(self):
        requirement = (
            "Applicants must be under 30 years old for Bachelor's study "
            "and under 35 years old for Master's study."
        )
        for age in (25, 32, 36):
            with self.subTest(age=age):
                result = evaluate_criterion(self.criterion(requirement), {"age": age})
                self.assertEqual(result["status"], "unknown")
                self.assertIn("more than one age threshold", result["explanation"])

    def test_separate_minimum_and_maximum_age_thresholds_remain_unknown(self):
        result = evaluate_criterion(
            self.criterion(
                "Minimum age is 18 years and maximum age is 30 years."
            ),
            {"age": 24},
        )
        self.assertEqual(result["status"], "unknown")

    def test_multiple_age_thresholds_with_employment_categories_remain_unknown(self):
        result = evaluate_criterion(
            self.criterion(
                "Maximum age is 35 years for general applicants and 40 years "
                "for public university faculty."
            ),
            {"age": 37, "regular_government_employee": False,
             "public_university_faculty": True, "approved_rd_researcher": False},
        )
        self.assertEqual(result["status"], "unknown")

    def test_single_strict_age_limit_keeps_boundary_exclusive(self):
        criterion = self.criterion("Applicants must be under 35 years old.")
        self.assertEqual(evaluate_criterion(criterion, {"age": 34})["status"], "pass")
        self.assertEqual(evaluate_criterion(criterion, {"age": 35})["status"], "fail")

    def test_reversed_age_range_is_not_treated_as_a_valid_rule(self):
        result = evaluate_criterion(
            self.criterion("Applicants must be between 30 and 18 years old."),
            {"age": 24},
        )
        self.assertEqual(result["status"], "unknown")
        self.assertIn("inconsistent", result["explanation"])

    def test_single_age_range_remains_comparable(self):
        criterion = self.criterion("Applicants must be between 18 and 30 years old.")
        self.assertEqual(evaluate_criterion(criterion, {"age": 24})["status"], "pass")
        self.assertEqual(evaluate_criterion(criterion, {"age": 31})["status"], "fail")


class PrimaryStudyLevelClassificationRegressionTests(unittest.TestCase):
    def criterion(self, kind, label, text, mandatory=True):
        return {
            "criterion_type": kind,
            "criterion_label": label,
            "requirement_text": text,
            "is_mandatory": mandatory,
        }

    def test_generic_scholarships_are_not_filtered_by_loose_degree_words_in_criteria(self):
        cases = (
            (
                "Rosa Luxemburg Study Scholarship",
                [self.criterion("study_level", "Academic qualification", "Bachelor-Studiengang: Förderung möglich. Eine Promotion wird nicht gefördert.")],
            ),
            (
                "Hanns Seidel Journalism Scholarship",
                [self.criterion("eligibility", "Eligibility", "Journalistische Ausbildung mit Master- oder Doktorstudium möglich.")],
            ),
            (
                "KAAD Scholarship Programme 2",
                [self.criterion("language_requirements", "Language requirements", "wish to pursue a master’s degree or a doctoral degree at a German university")],
            ),
        )
        for title, criteria in cases:
            with self.subTest(title=title):
                results = match_profile_to_scholarships(
                    [{"id": 1, "title": title}],
                    {1: criteria},
                    {"target_study_level": "bachelors", "current_education_level": "intermediate", "nationality": "Pakistani"},
                )
                self.assertEqual([item["id"] for item in results], [1])

    def test_explicit_title_level_markers_still_filter_wrong_level(self):
        for title in ("PhD Scholarship", "Promotionsstipendium", "Master's Scholarship"):
            with self.subTest(title=title):
                results = match_profile_to_scholarships(
                    [{"id": 1, "title": title}],
                    {1: [self.criterion("study_level", "Study level", "For advertised study level.")]},
                    {"target_study_level": "bachelors"},
                )
                self.assertEqual(results, [])


if __name__ == "__main__":
    unittest.main()
