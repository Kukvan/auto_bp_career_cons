import io
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError

from career_agent.hh import HHError
from career_agent.hh_rss import RSSClient, RSSFilters, RSSCollectionService, parse_feed
from career_agent.intake import IntakeService
from career_agent.market import ManualVacancyService
from career_agent.matching import compare_case
from career_agent.repository import CaseRepository, RevisionConflict
from career_agent.state import CareerGoal, decode_case, utc_now


FEED = '''<rss><channel><item><title>NLP Engineer</title>
<link>https://hh.ru/vacancy/123</link><pubDate>2026-12-01</pubDate>
<description><![CDATA[<p>Вакансия компании: Synthetic Lab</p><p>Регион: Санкт-Петербург</p>
<p>Предполагаемый уровень месячного дохода: не указан</p>]]></description>
</item><item><title>Duplicate</title><link>https://hh.ru/vacancy/123</link></item>
<item><title>Unsafe</title><link>https://example.invalid/vacancy/789</link></item>
</channel></rss>'''.encode('utf-8')


class Opener:
    def __init__(self, response=FEED):
        self.response, self.requests = response, []

    def open(self, request, timeout):
        self.requests.append(request)
        if isinstance(self.response, Exception):
            raise self.response
        return io.BytesIO(self.response)


class RSSTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.repo = CaseRepository(Path(self.folder.name) / 'cases.sqlite3')
        intake = IntakeService(self.repo)
        state = intake.create('rss-test', 'Private resume text',
            CareerGoal(role='NLP', seniority='middle', location='remote'),
            processing_consent=True, synthetic=True)
        self.state = intake.approve(state.case_id, state.revision, confirmed=True)
        self.opener = Opener()
        self.client = RSSClient(opener=self.opener, clock=lambda: 100)
        self.service = RSSCollectionService(self.repo, self.client)

    def tearDown(self):
        self.folder.cleanup()

    def collect(self, state=None, consent=True):
        state = state or self.state
        return self.service.collect(state.case_id, state.revision, RSSFilters('NLP'), consent=consent)

    def test_import_dedupe_provenance_no_requirements_and_cache(self):
        saved = self.collect()
        self.assertEqual(len(saved.vacancies), 1)
        vacancy = saved.vacancies[0]
        self.assertEqual(vacancy.employer_name, 'Synthetic Lab')
        self.assertEqual(vacancy.conditions.location.value, 'Санкт-Петербург')
        self.assertEqual(vacancy.requirements, [])
        self.assertEqual(saved.vacancy_search_report.duplicate_count, 1)
        self.assertEqual(saved.vacancy_search_report.skipped_count, 1)
        self.assertEqual(vacancy.import_method, 'hh_rss')
        self.assertEqual(decode_case(saved.to_dict()).vacancies[0].source_payload_json, vacancy.source_payload_json)
        saved = self.collect(saved)
        self.assertEqual(len(saved.vacancies), 1)
        self.assertEqual(saved.vacancy_search_report.request_count, 0)
        self.assertEqual(len(self.opener.requests), 1)
        self.assertNotIn('Private', self.opener.requests[0].full_url)
        self.assertIsNone(self.opener.requests[0].get_header('Authorization'))
        self.assertTrue(saved.consent.vacancy_search)

    def test_consent_and_revision_prevent_requests(self):
        with self.assertRaises(ValueError):
            self.collect(consent=False)
        self.assertEqual(self.opener.requests, [])
        self.collect()
        with self.assertRaises(RevisionConflict):
            self.collect()
        self.assertEqual(len(self.opener.requests), 1)

    def test_manual_enrichment_survives_repeat_search(self):
        saved = self.collect()
        text = saved.vacancies[0].source_text + '\nТребования:\nPython\nУсловия:\nГрафик: 5/2'
        saved = ManualVacancyService(self.repo).update_text(saved.case_id, saved.revision,
            saved.vacancies[0].vacancy_id, text)
        self.assertEqual(saved.vacancies[0].import_method, 'hh_rss_manual')
        self.assertEqual(saved.vacancies[0].requirements[0].skill_id, 'python')
        self.assertNotIn('Краткая карточка', ' '.join(saved.vacancies[0].extraction_warnings))
        saved = self.collect(saved)
        self.assertEqual(saved.vacancies[0].source_text, text)
        self.assertEqual(len(saved.vacancies), 1)
        decode_case(saved.to_dict())

    def test_access_denied_records_failure_and_stops_retries(self):
        self.opener.response = HTTPError('https://hh.ru', 403, 'Forbidden', {}, None)
        saved = self.collect()
        self.assertEqual(saved.vacancy_search_report.status, 'source_unavailable')
        self.assertFalse(saved.vacancies)
        saved = self.collect(saved)
        self.assertEqual(saved.vacancy_search_report.status, 'cooldown')
        self.assertEqual(len(self.opener.requests), 1)

    def test_xml_and_filters_reject_unsafe_input(self):
        for raw in (b'<!DOCTYPE rss><rss><channel/></rss>', b'<html/>', b'bad xml'):
            with self.assertRaises(HHError):
                parse_feed(raw, utc_now())
        for filters in (RSSFilters(''), RSSFilters('NLP', scope='remote'), RSSFilters('NLP', limit=21)):
            with self.assertRaises(ValueError):
                filters.url()

    def test_briefs_do_not_enter_matching(self):
        from career_agent.state import ResumeAnalysis
        saved = self.collect()
        saved.resume_analysis = ResumeAnalysis(summary='Synthetic profile')
        with self.assertRaisesRegex(ValueError, 'полный текст'):
            compare_case(saved)
        from copy import deepcopy
        full = deepcopy(saved.vacancies[0])
        full.vacancy_id = 'manual-full'
        full.import_method = 'manual'
        saved.vacancies.append(full)
        result = compare_case(saved)
        self.assertEqual([c.vacancy_id for c in result.comparisons], ['manual-full'])

    def test_existing_manual_hh_url_not_duplicated(self):
        state = ManualVacancyService(self.repo).add(self.state.case_id, self.state.revision,
            title='Manual NLP', url='https://spb.hh.ru/vacancy/123?from=search',
            employer='Synthetic Lab', text='Требования:\nPython')
        saved = self.collect(state)
        self.assertEqual(len(saved.vacancies), 1)
        self.assertEqual(saved.vacancies[0].import_method, 'manual')


if __name__ == '__main__':
    unittest.main()
