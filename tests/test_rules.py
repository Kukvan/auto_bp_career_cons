import json
import unittest
from pathlib import Path

from career_agent.rules import (
    aggregate_gaps, deduplicate_vacancies, market_skill_frequencies,
    match_one, summarize_vacancy,
)
from career_agent.pipeline import build_demo_state


class RuleTests(unittest.TestCase):
    def test_unmentioned_skill_is_unknown_not_missing(self):
        match = match_one({}, {"skill_id": "docker", "min_level": 1, "required": True})
        self.assertEqual(match["status"], "unknown")

    def test_mentioned_without_evidence_is_unknown(self):
        match = match_one({"docker": {"level": 2, "evidence": []}},
                          {"skill_id": "docker", "min_level": 1})
        self.assertEqual(match["status"], "unknown")

    def test_explicit_absence_is_missing(self):
        match = match_one({"kubernetes": {"explicit_absence": True, "level": None}},
                          {"skill_id": "kubernetes", "min_level": 1})
        self.assertEqual(match["status"], "missing")

    def test_confirmed_level_lower_is_partial(self):
        match = match_one({"rag": {"level": 1, "evidence": [{"source": "resume"}]}},
                          {"skill_id": "rag", "min_level": 2})
        self.assertEqual(match["status"], "partial")

    def test_confirmed_level_meets_requirement(self):
        match = match_one({"python": {"level": 3, "evidence": [{"source": "resume"}]}},
                          {"skill_id": "python", "min_level": 2})
        self.assertEqual(match["status"], "full")

    def test_requirement_without_level_is_unknown(self):
        match = match_one({"python": {"level": 3, "evidence": [{"source": "resume"}]}},
                          {"skill_id": "python", "required": True})
        self.assertEqual(match["status"], "unknown")

    def test_conflicting_absence_and_level_fails(self):
        with self.assertRaises(ValueError):
            match_one({"python": {"explicit_absence": True, "level": 2}},
                      {"skill_id": "python", "min_level": 1})

    def test_coverage_separate_must_have_and_unknown(self):
        vacancy = {"vacancy_id":"v1", "requirements":[
            {"skill_id":"python", "min_level":2,"required":True},
            {"skill_id":"docker", "min_level":1,"required":False},
        ]}
        result = summarize_vacancy([{"skill_id":"python", "level":3,
                                     "evidence":[{"source":"resume"}]}],vacancy)
        self.assertEqual(result["coverage_must_have"]["full_fraction"], 1.0)
        self.assertEqual(result["coverage_all"]["full_fraction"], .5)
        self.assertEqual(result["coverage_all"]["unknown_count"], 1)

    def test_empty_denominator_is_not_100_percent(self):
        result = summarize_vacancy([], {"vacancy_id":"v1", "requirements":[]})
        self.assertIsNone(result["coverage_all"]["full_fraction"])

    def test_dedup_exact_not_employer(self):
        v = [{"vacancy_id":"v1","source_id":"same","employer_id":"a"},
             {"vacancy_id":"v1copy","source_id":"same","employer_id":"a"},
             {"vacancy_id":"v2","source_id":"other","employer_id":"a"}]
        self.assertEqual(len(deduplicate_vacancies(v)), 2)

    def test_employers_distinct(self):
        vacs=[{"vacancy_id":"v1","employer_id":"employer-x", "requirements":[{"skill_id":"python"}]},
              {"vacancy_id":"v2","employer_id":"employer-x", "requirements":[{"skill_id":"python"}]}]
        freq=market_skill_frequencies(vacs)
        self.assertEqual(freq["python"]["unique_vacancies"], 2)
        self.assertEqual(freq["python"]["known_unique_employers"], 1)

    def test_demo_requires_approved_goal(self):
        with self.assertRaises(ValueError):
            build_demo_state({"case_id":"a", "goal":{"target_role":"engineer", "approved":False}})

    def test_demo_does_not_claim_completed(self):
        example=Path(__file__).resolve().parents[1]/"examples"/"demo_case.json"
        state=build_demo_state(json.loads(example.read_text(encoding="utf-8")))
        self.assertEqual(len(state["market"]["vacancies"]), 2)
        self.assertIn(state["status"], {"draft_ready", "needs_review"})
        self.assertEqual(state["mode"], "offline_demo")
        self.assertTrue(any(g["skill_id"] == "docker" and g["verification_required"] for g in state["skill_gaps"]))


if __name__ == "__main__":
    unittest.main()
