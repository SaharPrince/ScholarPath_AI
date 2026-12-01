import unittest

from app import main as api
from app.germany_guide import GUIDE_VERSION, get_germany_guide


class GermanyGuideTests(unittest.TestCase):
    def test_guide_has_eight_clear_steps_in_order(self):
        guide = get_germany_guide()
        ids = [section["id"] for section in guide["sections"]]
        self.assertEqual(
            ids,
            [
                "choose-course",
                "find-scholarship",
                "prepare-applications",
                "student-visa",
                "money-and-housing",
                "travel",
                "arrival",
                "stay-safe",
            ],
        )
        self.assertEqual(guide["version"], GUIDE_VERSION)

    def test_each_step_is_simple_and_has_official_links(self):
        guide = get_germany_guide()
        self.assertEqual(len(guide["sections"]), 8)
        for section in guide["sections"]:
            self.assertTrue(section["title"])
            self.assertTrue(section["subtitle"])
            self.assertEqual(len(section["items"]), 1)
            item = section["items"][0]
            self.assertTrue(item["title"])
            self.assertGreaterEqual(len(item["bullets"]), 1)
            self.assertLessEqual(len(item["bullets"]), 3)
            for bullet in item["bullets"]:
                self.assertTrue(bullet.strip())
            for link in item["links"]:
                self.assertTrue(link["url"].startswith("https://"))
                self.assertTrue(link["label"])

    def test_guide_keeps_important_application_and_visa_safeguards(self):
        guide = get_germany_guide()
        content = " ".join(
            bullet
            for section in guide["sections"]
            for item in section["items"]
            for bullet in item["bullets"]
        ).lower()
        self.assertIn("uni-assist", content)
        self.assertIn("current amount of money", content)
        self.assertIn("do not rely on old lists", content)
        self.assertIn("do not book", content)
        self.assertIn("current student work rules", content)

    def test_guide_includes_minor_safety_and_scam_warnings(self):
        guide = get_germany_guide()
        content = " ".join(
            bullet
            for section in guide["sections"]
            for item in section["items"]
            for bullet in item["bullets"]
        ).lower()
        self.assertIn("under 18", content)
        self.assertIn("parent or legal guardian", content)
        self.assertIn("guarantee", content)
        self.assertIn("one-time codes", content)
        self.assertIn("do not require agents", content)
        self.assertIn("references independently", content)
        self.assertIn("written list of services and fees", content)

    def test_guide_uses_live_official_pages_for_changeable_information(self):
        guide = get_germany_guide()
        content = " ".join(
            bullet
            for section in guide["sections"]
            for item in section["items"]
            for bullet in item["bullets"]
        ).lower()
        self.assertNotIn("€11,904", content)
        self.assertNotIn("140 full days", content)
        self.assertIn("current amount of money", content)
        self.assertIn("current student work rules", content)

    def test_guide_api_returns_the_simple_checklist(self):
        result = api.germany_guide()
        self.assertEqual(result["country"], "Germany")
        self.assertEqual(result["audience"], "Students planning to travel from Pakistan")
        self.assertEqual(len(result["sections"]), 8)
        self.assertIn("starting checklist", result["notice"].lower())
        self.assertIn("confirm current details", result["notice"].lower())


if __name__ == "__main__":
    unittest.main()
