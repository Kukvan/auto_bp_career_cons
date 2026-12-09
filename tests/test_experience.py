"""Synthetic experience fixtures; no personal resume text."""
import unittest
from dataclasses import asdict

from career_agent.candidate import validate_profile
from career_agent.experience import extract_experience_source
from career_agent.state import CaseState, decode_case

RESUME = '''SYNTHETIC RESUME
ОПЫТ
ML Engineer
Example Alpha
01/2025 – 03/2026 · Remote
Built a retrieval service. Latency was 2–3 seconds.
Improved Recall@5 to 88% and MRR to 93%.
Indexed 120000 documents with no downtime.
NLP Engineer
Example Beta
02/2024 – 12/2024 · Remote
Trained a classifier: F1-score from 0.71 to 0.86.
Reduced latency by 24 % and improved Precision@5 by 0.11.
Deployed Python services with Docker.
Web Developer
Example Web
01/2023 – 01/2024 · Remote
Built a calculator; repeat purchases increased by 14 %.
О СЕБЕ
Synthetic summary, not an achievement.
ОБРАЗОВАНИЕ
01/2019 – 06/2023
Synthetic degree
'''


class ExperienceTests(unittest.TestCase):
    def test_all_jobs_achievements_and_numbers_preserved_with_exact_spans(self):
        source = extract_experience_source(RESUME)
        self.assertEqual(len(source.entries), 3)
        self.assertEqual(source.text, RESUME[source.start:source.end])
        self.assertNotIn('Synthetic summary', source.text)
        self.assertNotIn('Synthetic degree', source.text)
        self.assertEqual([len(e.achievements) for e in source.entries], [3, 3, 1])
        self.assertEqual(source.entries[2].organization, 'Example Web')
        for entry in source.entries:
            self.assertEqual(entry.source_text, RESUME[entry.source_start:entry.source_end])
            self.assertEqual(entry.evidence_quote, entry.source_text)
            for achievement in entry.achievements:
                self.assertEqual(achievement.text, RESUME[achievement.source_start:achievement.source_end])
                self.assertEqual(achievement.text, achievement.evidence_quote)
        for value in ('2–3 seconds', 'Recall@5 to 88%', 'MRR to 93%', '120000',
                      '0.71 to 0.86', '24 %', 'Precision@5 by 0.11', '14 %'):
            self.assertIn(value, '\n'.join(a.text for e in source.entries for a in e.achievements))
        self.assertNotIn('F1-score', source.entries[0].source_text)
        self.assertNotIn('repeat purchases', source.entries[1].source_text)

    def test_source_recovers_jobs_and_metrics_omitted_or_rephrased_by_model(self):
        result = {'status': 'draft_profile', 'profile': {'summary': 'Short summary', 'experience': [
            {'organization': 'Example Alpha', 'evidence_quote': 'Built a retrieval service.'},
            {'organization': 'Example Web', 'evidence_quote': 'Invented paraphrase without metrics'}]}}
        profile, _ = validate_profile(result, RESUME, 'synthetic-resume', 4)
        self.assertEqual(len(profile.experience), 3)
        self.assertTrue(profile.experience_extraction_version)
        self.assertEqual(profile.validation_warnings, [])
        self.assertIn('0.71 to 0.86', profile.experience[1].achievements[0].text)
        self.assertIn('14 %', profile.experience[2].achievements[0].text)
        self.assertEqual(profile.summary, 'Short summary')
        # New fields have defaults for old snapshots and survive storage decoding.
        state = CaseState('synthetic', resume_analysis=profile)
        restored = decode_case(state.to_dict())
        self.assertEqual(asdict(restored.resume_analysis), asdict(profile))

    def test_crlf_and_indentation_keep_numeric_notation_and_offsets(self):
        resume = RESUME.replace('\n', '\r\n').replace('Improved Recall', '  Improved Recall')
        source = extract_experience_source(resume)
        self.assertEqual(len(source.entries), 3)
        for entry in source.entries:
            for achievement in entry.achievements:
                self.assertEqual(achievement.text, resume[achievement.source_start:achievement.source_end])

    def test_ambiguous_layout_keeps_full_section_without_claiming_completeness(self):
        resume = 'ОПЫТ\nExample job, 2021–2023. Result: 17 %.\nОБРАЗОВАНИЕ\nDegree'
        source = extract_experience_source(resume)
        self.assertIsNone(source.entries)
        self.assertIn('17 %', source.text)
        profile, _ = validate_profile({'status': 'draft_profile', 'profile': {'summary': 'draft'}},
                                      resume, 'synthetic', 1)
        self.assertFalse(profile.experience_extraction_version)
        self.assertIn('17 %', profile.experience_source_text)
        self.assertTrue(profile.validation_warnings)

    def test_fabricated_achievement_cannot_pass_with_an_unrelated_real_quote(self):
        profile, _ = validate_profile({'status': 'draft_profile', 'profile': {'summary': 'draft',
            'experience': [{'evidence_quote': 'Used Python.', 'source_text': 'Invented 99%',
                            'extraction_method': 'source_layout', 'achievements': [
                                {'text': 'Improved quality by 99%', 'evidence_quote': 'Used Python.'}]}]}},
            'Used Python.', 'synthetic', 1)
        self.assertEqual(profile.experience[0].achievements, [])
        self.assertEqual(profile.experience[0].source_text, '')
        self.assertEqual(profile.experience[0].extraction_method, 'llm')
