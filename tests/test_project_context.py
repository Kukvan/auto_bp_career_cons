import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class ProjectContextTests(unittest.TestCase):
    def test_six_stage_tobe_exists(self):
        content = (ROOT / 'references/architecture/TO_BE_sequence.mmd').read_text(encoding='utf-8')
        self.assertTrue(content.startswith('sequenceDiagram\nautonumber'))
        self.assertEqual(sum(line.lstrip().startswith('rect ') for line in content.splitlines()), 6)
        self.assertNotIn('participant CRM', content)
        for actor in ('AIP', 'AIM', 'AID', 'CAS', 'CON', 'EXP'):
            self.assertIn(f'participant {actor} as ', content)
        self.assertIn('par Профиль кандидата', content)

    def test_55_capabilities(self):
        records = json.loads((ROOT / 'references/architecture/skill_catalog.json').read_text(encoding='utf-8'))
        self.assertEqual(len(records), 55)
        self.assertEqual(len({record['id'] for record in records}), 55)
        for entry in records:
            self.assertTrue(all(entry[field] for field in ('id', 'name', 'input', 'output', 'mechanism')))

    def test_codex_skills_have_frontmatter(self):
        manifests = list((ROOT / '.agents/skills').glob('*/SKILL.md'))
        self.assertEqual(len(manifests), 7)
        for manifest in manifests:
            text = manifest.read_text(encoding='utf-8')
            self.assertTrue(text.startswith('---\nname: '))
            self.assertIn('\ndescription: ', text)
            self.assertIn('\n---\n', text)

    def test_traceability_and_source_available(self):
        self.assertTrue((ROOT / 'references/source/AS_IS_no_CRM.md').exists())
        analysis = (ROOT / 'references/source/automation_analysis_51.md').read_text(encoding='utf-8')
        self.assertIn('51 точка', analysis)
        trace = (ROOT / 'docs/TRACEABILITY.md').read_text(encoding='utf-8')
        self.assertIn('50–51', trace)


if __name__ == '__main__':
    unittest.main()
