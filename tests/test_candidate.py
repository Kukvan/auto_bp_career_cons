import json
import unittest
from unittest.mock import patch, MagicMock

from career_agent.candidate import N8nProfileClient, ProfileResponseError, validate_profile


def response(skills=None):
    return {'status': 'draft_profile', 'profile': {'summary': 'AI draft', 'skills': skills or [],
                                                'experience': [], 'projects': [], 'uncertainties': []}}


class CandidateTests(unittest.TestCase):
    def test_aliases_dedup_and_provenance_without_inferred_level(self):
        result = response([{'skill_id': 'anything', 'label': name, 'level': 5,
                            'evidence_quote': 'Использовал sklearn и scikit-learn.'}
                           for name in ('sklearn', 'scikit-learn')])
        profile, skills = validate_profile(result, 'Использовал sklearn и scikit-learn.', 'resume-1', 3)
        self.assertEqual(len(skills), 1)
        self.assertEqual(skills[0].skill_id, 'scikit-learn')
        self.assertIsNone(skills[0].level)
        self.assertFalse(skills[0].explicit_absence)
        self.assertEqual(skills[0].evidence[0].source_id, 'resume-1')
        self.assertEqual(len(skills[0].evidence), 1)
        self.assertEqual(profile.source_revision, 3)
        self.assertTrue(profile.normalization_version)
        self.assertEqual(len(profile.skills), 1)
        # Re-import replaces rather than appends; source data is not mutated.
        _, repeated = validate_profile(result, 'Использовал sklearn и scikit-learn.', 'resume-1', 3)
        self.assertEqual([s.skill_id for s in repeated], [s.skill_id for s in skills])
        self.assertEqual(result['profile']['skills'][0]['level'], 5)

    def test_distinct_technologies_and_missing_quote_stays_unknown(self):
        _, skills = validate_profile(response([{'skill_id': 'python', 'label': s}
                                               for s in ('C++', 'C#', 'SQL', 'Postgres')]), '', 'resume', 1)
        self.assertEqual([s.skill_id for s in skills], ['c++', 'c#', 'sql', 'postgresql'])
        self.assertTrue(all(s.assessment_status == 'unverified' and not s.evidence for s in skills))

    def test_fabricated_or_unrelated_skill_quote_is_quarantined(self):
        for quote in ('Used Python.', 'Used SQL.'):
            with self.subTest(quote=quote):
                profile, skills = validate_profile(response([
                    {'skill_id': 'python', 'label': 'Python', 'evidence_quote': quote},
                    {'skill_id': 'sql', 'label': 'SQL', 'evidence_quote': 'Used SQL.'}]),
                    'Used SQL.', 'resume', 1)
                self.assertIsNone(profile.skills[0].evidence_quote)
                self.assertEqual(skills[0].assessment_status, 'unverified')
                self.assertEqual(skills[0].evidence, [])
                self.assertIsNone(skills[0].level)
                self.assertFalse(skills[0].explicit_absence)
                self.assertEqual(skills[1].evidence[0].quote_or_span, 'Used SQL.')
                self.assertTrue(profile.validation_warnings)
                self.assertTrue(profile.uncertainties)
        payload = response()
        payload['profile']['experience'] = [{'role': 'Engineer', 'evidence_quote': 'Invented employer'},
                                            {'role': 'Engineer', 'evidence_quote': 'Used SQL.'}]
        payload['profile']['projects'] = [{'name': 'Invented project', 'evidence_quote': ''}]
        profile, _ = validate_profile(payload, 'Used SQL.', 'resume', 1)
        self.assertEqual(len(profile.experience), 1)
        self.assertEqual(profile.experience[0].evidence_quote, 'Used SQL.')
        self.assertEqual(profile.projects, [])
        self.assertEqual(len(profile.validation_warnings), 3)

    def test_whitespace_normalization_and_absent_quote_do_not_invent_proof(self):
        payload = response([{'skill_id': 'python', 'label': 'Python', 'evidence_quote': 'Used Python.'},
                            {'skill_id': 'sql', 'label': 'SQL', 'evidence_quote': None}])
        profile, skills = validate_profile(payload, 'Used\nPython.', 'resume', 1)
        self.assertEqual(len(skills[0].evidence), 1)
        self.assertEqual(skills[1].evidence, [])
        self.assertEqual(profile.validation_warnings, [])

    def test_missing_model_quote_can_use_literal_resume_mention_without_level(self):
        payload = response([{'skill_id': 'anything', 'label': 'Python'},
                            {'skill_id': 'sql', 'label': 'SQL'}])
        resume = 'Skills\nPython, Postgres\nProjects'
        profile, skills = validate_profile(payload, resume, 'resume', 1)
        self.assertIn(skills[0].evidence[0].quote_or_span, resume)
        self.assertIsNone(skills[0].level)
        self.assertEqual(skills[0].assessment_status, 'observed')
        # PostgreSQL must not become SQL through substring matching.
        self.assertEqual(skills[1].evidence, [])
        self.assertIsNone(profile.skills[1].evidence_quote)

    def test_schema_and_confidence_validation(self):
        for payload in ([], {'status': 'ok'}, response([{'skill_id': 'x', 'label': 'x', 'confidence': 2}])):
            with self.subTest(payload=payload), self.assertRaises(ProfileResponseError):
                validate_profile(payload, 'x', 'resume', 1)

    def test_client_utf8_bounded_response_and_no_hidden_retry(self):
        client = N8nProfileClient('https://example.invalid/webhook/test')
        mock_response = MagicMock()
        mock_response.__enter__.return_value.read.return_value = json.dumps(response()).encode()
        with patch('career_agent.candidate.urlopen', return_value=mock_response) as send:
            client.analyze('case', 'Резюме: Python')
            self.assertIn('Резюме'.encode(), send.call_args.args[0].data)
            self.assertEqual(send.call_count, 1)
        with patch('career_agent.candidate.urlopen') as send:
            with self.assertRaises(ValueError):
                N8nProfileClient('').analyze('case', 'resume')
            send.assert_not_called()
