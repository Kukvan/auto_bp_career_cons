import unittest

from career_agent.candidate import validate_profile
from career_agent.languages import extract_languages


class LanguageTests(unittest.TestCase):
    def test_explicit_levels_and_provenance_without_inferred_scales(self):
        resume = 'ЯЗЫКИ\nАнглийский язык — B2\nРусский — родной\nFrench\nPython C1\nPostgres advanced'
        languages, warnings = extract_languages(resume, 'synthetic-resume')
        self.assertEqual([(x.language_id, x.proficiency) for x in languages],
                         [('english', 'B2'), ('russian', 'родной'), ('french', None)])
        self.assertEqual(warnings, [])
        for language in languages:
            self.assertEqual(language.evidence[0].source_id, 'synthetic-resume')
            self.assertIn(language.evidence[0].quote_or_span, resume)

    def test_conflicting_language_levels_are_not_silently_selected(self):
        languages, warnings = extract_languages('English B1\nEnglish B2', 'synthetic')
        self.assertEqual(len(languages), 1)
        self.assertIsNone(languages[0].proficiency)
        self.assertEqual(len(languages[0].evidence), 2)
        self.assertTrue(warnings)

    def test_technology_levels_removed_and_languages_separated_from_skills(self):
        result = {'status': 'draft_profile', 'profile': {'summary': 'draft', 'skills': [
            {'skill_id': 'python', 'label': 'Python', 'level': 5},
            {'skill_id': 'postgres', 'label': 'Postgres', 'level': 3},
            {'skill_id': 'english', 'label': 'English', 'level': 5}], 'uncertainties': [
                {'topic': 'python', 'question': 'Какой уровень Python?', 'reason': 'Old level question'},
                {'topic': 'python', 'question': 'Какие проекты реализованы?', 'reason': 'Need project detail'}]}}
        profile, skills = validate_profile(result, 'Python, Postgres\nEnglish — B2', 'synthetic', 1)
        self.assertEqual([s.skill_id for s in skills], ['python', 'postgresql'])
        self.assertTrue(all(s.level is None for s in skills))
        self.assertTrue(all(s.level is None for s in profile.skills))
        self.assertEqual(len(profile.uncertainties), 1)
        self.assertEqual(profile.languages[0].proficiency, 'B2')

    def test_no_language_level_inferred_from_employer_or_model(self):
        result = {'status': 'draft_profile', 'profile': {'summary': 'draft', 'skills': [
            {'skill_id': 'english', 'label': 'English', 'level': 5}]}}
        profile, _ = validate_profile(result, 'Worked for a British employer.', 'synthetic', 1)
        self.assertEqual(profile.languages, [])
        self.assertEqual(profile.skills, [])
