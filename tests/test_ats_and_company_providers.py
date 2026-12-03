import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import _support

from job_radar.http import FetchError
from job_radar.models import Board
from job_radar.providers import (
    momo,
    netcompany,
    oracle_cloud,
    qtsc,
    smartrecruiters,
    workday,
)


def _text_fixture(name: str) -> str:
    return (_support.ROOT / "tests" / "fixtures" / name).read_text(encoding="utf-8")


class SmartRecruitersProviderTests(unittest.TestCase):
    def test_parse_jobs_from_fixture(self):
        board = Board("smartrecruiters", "BoschGroup", "Bosch Vietnam")
        jobs = smartrecruiters.parse_jobs(_support.fixture("smartrecruiters.json"), board)
        self.assertEqual(len(jobs), 2)

        first, second = jobs
        self.assertEqual(first.source_id, "744000164752264")
        self.assertEqual(first.location, "Ho Chi Minh, Vietnam")
        self.assertFalse(first.remote)
        self.assertEqual(first.workplace_type, "Hybrid")
        self.assertEqual(first.employment_type, "Internship")
        self.assertEqual(
            first.job_url,
            "https://jobs.smartrecruiters.com/BoschGroup/744000164752264",
        )
        self.assertEqual(first.apply_url, first.job_url)
        self.assertEqual(first.posted_at.year, 2026)
        self.assertIn("Java and Spring Boot", first.description)
        self.assertEqual(first.provenance.get("department"), "Engineering")

        self.assertTrue(second.remote)
        self.assertEqual(second.workplace_type, "Remote")
        self.assertIn("Software Development", second.description)

    def test_fetch_enriches_bounded_details_and_skips_senior(self):
        board = Board(
            "smartrecruiters",
            "BoschGroup",
            "Bosch Vietnam",
            options={"country": "vn", "max_pages": 2, "max_details": 1},
        )
        listing_payload = {
            "totalFound": 2,
            "content": [
                {
                    "id": "sr-senior",
                    "name": "Senior Engineering Manager",
                    "company": {"identifier": "BoschGroup"},
                    "location": {"city": "Ho Chi Minh", "country": "vn"},
                },
                {
                    "id": "sr-intern",
                    "name": "Java Intern",
                    "company": {"identifier": "BoschGroup"},
                    "location": {"city": "Ho Chi Minh", "country": "vn"},
                },
            ],
        }
        detail_payload = {
            "id": "sr-intern",
            "jobAd": {
                "sections": {
                    "jobDescription": {"text": "<p>0-1 years Java experience welcome.</p>"}
                }
            },
        }
        calls = []

        def fake_request_json(url, allowed_hosts, **_kwargs):
            calls.append((url, allowed_hosts))
            if "/postings/sr-intern" in url:
                return detail_payload
            if "/postings?" in url:
                return listing_payload
            raise FetchError("unexpected url")

        with patch("job_radar.providers.smartrecruiters.request_json", side_effect=fake_request_json):
            jobs = smartrecruiters.fetch(board, sleep=lambda _d: None)

        self.assertEqual(len(jobs), 2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1], {"api.smartrecruiters.com"})
        self.assertIn("country=vn", calls[0][0])
        self.assertIn("/postings/sr-intern", calls[1][0])
        self.assertIn("0-1 years Java experience welcome.", jobs[1].description)

    def test_malformed_payload_raises(self):
        with self.assertRaises(ValueError):
            smartrecruiters.parse_jobs({"content": None}, Board("smartrecruiters", "BoschGroup", "Bosch"))


class WorkdayProviderTests(unittest.TestCase):
    def test_parse_jobs_from_fixture(self):
        board = Board(
            "workday",
            "nab",
            "NAB Vietnam",
            options={"host": "nab.wd3.myworkdayjobs.com", "tenant": "nab", "site": "NAB_Careers"},
        )
        ref = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
        jobs = workday.parse_jobs(_support.fixture("workday.json"), board, now=ref)
        self.assertEqual(len(jobs), 2)

        first, second = jobs
        self.assertEqual(first.source_id, "JR122139")
        self.assertEqual(
            first.job_url,
            "https://nab.wd3.myworkdayjobs.com/NAB_Careers/job/Ho-Chi-Minh-City-Vietnam/Associate-Software-Engineer_JR122139",
        )
        self.assertEqual(first.apply_url, first.job_url)
        self.assertEqual(first.posted_at, datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc))
        self.assertEqual(second.source_id, "R0148090")
        self.assertIsNone(second.posted_at)

    def test_rejects_non_myworkdayjobs_host(self):
        board = Board(
            "workday",
            "bad",
            "Bad",
            options={"host": "evil.example.com", "tenant": "bad", "site": "Careers"},
        )
        with self.assertRaises(ValueError):
            workday.fetch(board, sleep=lambda _d: None)

    def test_fetch_paginates_and_sends_cxs_post(self):
        board = Board(
            "workday",
            "nab",
            "NAB Vietnam",
            options={
                "host": "nab.wd3.myworkdayjobs.com",
                "tenant": "nab",
                "site": "NAB_Careers",
                "search_text": "Vietnam",
                "max_pages": 2,
            },
        )
        page0 = {
            "total": 21,
            "jobPostings": [
                {
                    "title": f"Role {i}",
                    "externalPath": f"/job/HCMC/Role-{i}_JR{i}",
                    "locationsText": "Ho Chi Minh City, Vietnam",
                    "postedOn": "Posted Today",
                    "bulletFields": [f"JR{i}"],
                }
                for i in range(20)
            ],
        }
        page1 = {
            "total": 21,
            "jobPostings": [
                {
                    "title": "Role 20",
                    "externalPath": "/job/HCMC/Role-20_JR20",
                    "locationsText": "Ho Chi Minh City, Vietnam",
                    "postedOn": "Posted Yesterday",
                    "bulletFields": ["JR20"],
                }
            ],
        }
        calls = []

        def fake_request_json(url, allowed_hosts, method="GET", data=None, **_kwargs):
            calls.append((url, allowed_hosts, method, data))
            return page0 if len(calls) == 1 else page1

        with patch("job_radar.providers.workday.request_json", side_effect=fake_request_json):
            jobs = workday.fetch(board, sleep=lambda _d: None)

        self.assertEqual(len(jobs), 21)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1], {".myworkdayjobs.com"})
        self.assertEqual(calls[0][2], "POST")
        self.assertIn(b'"offset": 0', calls[0][3])
        self.assertIn(b'"offset": 20', calls[1][3])


class OracleCloudProviderTests(unittest.TestCase):
    def test_parse_jobs_from_fixture(self):
        board = Board(
            "oracle_cloud",
            "CX_3",
            "ELCA Vietnam",
            options={"host": "iaaras.fa.ocs.oraclecloud.com"},
        )
        jobs = oracle_cloud.parse_jobs(_support.fixture("oracle_cloud.json"), board)
        self.assertEqual(len(jobs), 2)

        first, second = jobs
        self.assertEqual(first.source_id, "2638")
        self.assertEqual(first.title, "Junior Java Software Engineer")
        self.assertEqual(first.location, "Ho Chi Minh, Viet Nam")
        self.assertFalse(first.remote)
        self.assertEqual(first.workplace_type, "Hybrid")
        self.assertEqual(
            first.job_url,
            "https://iaaras.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_3/job/2638",
        )
        self.assertEqual(first.apply_url, first.job_url)
        self.assertEqual(first.posted_at.isoformat(), "2026-11-28T00:00:00")
        self.assertEqual(first.provenance.get("deadline_at"), "2026-12-20")
        self.assertIn("enterprise Java and Spring Boot", first.description)

        self.assertTrue(second.remote)
        self.assertEqual(second.workplace_type, "Remote")
        self.assertNotIn("deadline_at", second.provenance)
        self.assertIn("Software Engineering", second.description)

    def test_rejects_non_oraclecloud_host(self):
        board = Board("oracle_cloud", "CX_3", "ELCA", options={"host": "bad.example.com"})
        with self.assertRaises(ValueError):
            oracle_cloud.fetch(board)

    def test_fetch_calls_expected_finder_url(self):
        board = Board(
            "oracle_cloud",
            "CX_3",
            "ELCA Vietnam",
            options={"host": "iaaras.fa.ocs.oraclecloud.com"},
        )
        fixture_payload = _support.fixture("oracle_cloud.json")
        with patch("job_radar.providers.oracle_cloud.request_json", return_value=fixture_payload) as mock_req:
            jobs = oracle_cloud.fetch(board)

        self.assertEqual(len(jobs), 2)
        url, hosts = mock_req.call_args.args[:2]
        self.assertEqual(hosts, {".oraclecloud.com"})
        self.assertIn("siteNumber=CX_3", url)


class MoMoProviderTests(unittest.TestCase):
    def test_parse_jobs_from_fixture(self):
        board = Board("momo", "momo", "MoMo")
        jobs = momo.parse_jobs(_text_fixture("momo.html"), board)
        self.assertEqual(len(jobs), 2)

        talent, regular = jobs
        self.assertEqual(talent.source_id, "20526")
        self.assertTrue(talent.provenance.get("is_momo_talent"))
        self.assertIn("MoMo Talent program (fresher / trainee / student friendly)", talent.description)
        self.assertEqual(
            talent.job_url,
            "https://momo.careers/jobs/trainee-software-development-engineers-in-test-sdets-20526",
        )
        self.assertEqual(talent.apply_url, talent.job_url)

        self.assertFalse(regular.provenance.get("is_momo_talent"))
        self.assertNotIn("MoMo Talent program", regular.description)

    def test_fetch_paginates_pages_and_merges_talent(self):
        board = Board("momo", "momo", "MoMo", options={"max_pages": 2})
        page1 = _text_fixture("momo.html").replace('"PageCount": 1', '"PageCount": 3')
        page2 = _text_fixture("momo.html").replace('"jobId": "20526"', '"jobId": "20527"').replace(
            '"jobId": "20699"', '"jobId": "20700"'
        )
        talent_page = """
        <html><body><script id="__NEXT_DATA__" type="application/json">
        {"props":{"pageProps":{"talentJobs":[
          {"jobId":"20521","isMoMoTalent":true,"jobTitle":"Trainee - Software Engineering",
           "location":"Hồ Chí Minh","jobType":"Fulltime","subdirectory":"trainee-se-20521",
           "jobDetail":{"jobDesc":"<p>0-1 years experience; fresh graduates welcome.</p>"}}
        ]}}}
        </script></body></html>
        """
        calls = []

        def fake_request_text(url, allowed_hosts, **_kwargs):
            calls.append((url, allowed_hosts))
            if url == momo.TALENT_URL:
                return talent_page
            return page1 if "page=2" not in url else page2

        with patch("job_radar.providers.momo.request_text", side_effect=fake_request_text):
            jobs = momo.fetch(board, sleep=lambda _d: None)

        self.assertEqual(len(jobs), 5)
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0][1], {"momo.careers"})
        self.assertTrue(calls[1][0].endswith("?page=2"))
        self.assertEqual(calls[2][0], momo.TALENT_URL)
        self.assertIn("fresh graduates welcome.", jobs[-1].description)
        self.assertTrue(jobs[-1].provenance.get("is_momo_talent"))

    def test_missing_next_data_raises(self):
        with self.assertRaises(ValueError):
            momo.parse_jobs("<html><body>No data</body></html>", Board("momo", "momo", "MoMo"))


class NetcompanyProviderTests(unittest.TestCase):
    def test_parse_jobs_filters_vietnam_deduplicates_and_parses_detail(self):
        board = Board("netcompany", "netcompany", "Netcompany Vietnam")
        detail_html = """
        <html><body><main>
          <h1>Graduate Software Developer - Java / .NET</h1>
          <a href="https://jobs.smartrecruiters.com/Netcompany1/744000148135279?oga=true">Apply for vacancy</a>
          <div class="col-span-12 max-w-75ch">
            <h5>Company Description</h5>
            <div><p>Join our Ho Chi Minh City engineering center. Fresh graduates welcome.</p></div>
          </div>
        </main></body></html>
        """
        jobs = netcompany.parse_jobs(
            _text_fixture("netcompany.html"),
            board,
            detail_pages={"https://netcompany.com/job/REF510F-Ho-Chi-Minh-City/": detail_html},
        )
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0].source_id, "REF510F-Ho-Chi-Minh-City")
        self.assertEqual(jobs[0].title, "Graduate Software Developer - Java / .NET")
        self.assertEqual(
            jobs[0].apply_url,
            "https://jobs.smartrecruiters.com/Netcompany1/744000148135279?oga=true",
        )
        self.assertIn("Fresh graduates welcome.", jobs[0].description)
        self.assertEqual(jobs[1].source_id, "REF1003G-Vietnam-Remote")

    def test_fetch_uses_sleep_and_survives_detail_error(self):
        board = Board("netcompany", "netcompany", "Netcompany Vietnam")
        list_html = _text_fixture("netcompany.html")
        sleeps = []

        def fake_request_text(url, allowed_hosts, **_kwargs):
            self.assertEqual(allowed_hosts, {"netcompany.com"})
            if url == netcompany.LIST_URL:
                return list_html
            raise FetchError("HTTP 503")

        with patch("job_radar.providers.netcompany.request_text", side_effect=fake_request_text):
            jobs = netcompany.fetch(board, sleep=sleeps.append)

        self.assertEqual(len(jobs), 2)
        self.assertEqual(sleeps, [0.3])


class QtscProviderTests(unittest.TestCase):
    def test_parse_jobs_deduplicates_sorts_newest_and_parses_nested_content(self):
        board = Board("qtsc", "qtsc", "QTSC")
        tma_detail = """
        <html><body>
          <div class="vs-content pb-3">
            <div><p>TMA Internship Batch 54 welcomes final-year students.</p></div>
            <div><ul><li>AI Engineer</li><li>Full Stack Developer</li></ul></div>
          </div>
        </body></html>
        """
        jobs = qtsc.parse_jobs(
            _text_fixture("qtsc.html"),
            board,
            detail_pages={"https://www.qtsc.com.vn/tin-tuc/tma-tuyen-thuc-tap-sinh-khoa-54": tma_detail},
        )
        self.assertEqual(len(jobs), 2)
        newest, older = jobs
        self.assertEqual(newest.source_id, "tma-tuyen-thuc-tap-sinh-khoa-54")
        self.assertEqual(newest.company, "TMA")
        self.assertEqual(newest.posted_at.strftime("%Y-%m-%d"), "2026-11-30")
        self.assertIn("TMA Internship Batch 54 welcomes final-year students.", newest.description)
        self.assertIn("Full Stack Developer", newest.description)

        self.assertEqual(older.source_id, "digiex-group-tuyen-dung-fullstack-engineer")
        self.assertEqual(older.company, "DigiEx Group")
        self.assertEqual(older.posted_at.strftime("%Y-%m-%d"), "2026-11-06")

    def test_fetch_caps_details_at_15(self):
        board = Board("qtsc", "qtsc", "QTSC")
        cards = "\n".join(
            f'<div class="news-item"><time>{10 + i:02d}/11/2026</time>'
            f'<a href="tin-tuc/company-{i}-tuyen-dev"><b>Company {i} tuyển Dev</b></a></div>'
            for i in range(18)
        )
        list_html = f"<html><body>{cards}</body></html>"
        detail_urls = []

        def fake_request_text(url, allowed_hosts, **_kwargs):
            self.assertEqual(allowed_hosts, {"www.qtsc.com.vn"})
            if url == qtsc.LIST_URL:
                return list_html
            detail_urls.append(url)
            return '<div class="vs-content pb-3"><div>Detail body</div></div>'

        with patch("job_radar.providers.qtsc.request_text", side_effect=fake_request_text):
            jobs = qtsc.fetch(board, sleep=lambda _d: None)

        self.assertEqual(len(jobs), 18)
        self.assertEqual(len(detail_urls), 15)


if __name__ == "__main__":
    unittest.main()
