try:
    import _support
except ImportError:
    from tests import _support

import builtins
import io
import json
import sys
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pandas as pd

from job_radar.http import FetchError
from job_radar.models import Board
from job_radar.providers import (
    careerlink,
    itviec,
    jobspy_plugin,
    topdev,
    universities,
    vietnamworks,
    ybox,
)


class VietnamWorksProviderTests(unittest.TestCase):
    def test_parse_jobs_extracts_experience_level_and_full_description(self):
        board = Board("vietnamworks", "vietnamworks", "VietnamWorks")
        payload = {
            "data": [
                {
                    "jobId": 101,
                    "jobTitle": "Java &amp; Spring Boot Fresher",
                    "companyName": "Acme VN",
                    "alias": "java-fresher",
                    "jobUrl": "https://www.vietnamworks.com/java-fresher-101-jv",
                    "approvedOn": "2026-12-01T08:00:00+07:00",
                    "expiredOn": "2026-12-20T23:59:59+07:00",
                    "yearsOfExperience": 1,
                    "jobLevelVI": "Mới tốt nghiệp",
                    "jobDescription": "<p>Build REST APIs.</p>",
                    "jobRequirement": "<ul><li>Java 17</li></ul>",
                    "benefits": "<p>Paid allowance</p>",
                },
                {
                    "jobId": 102,
                    "jobTitle": "Backend Intern",
                    "companyName": "Beta Tech",
                    "alias": "backend-intern",
                    "approvedOn": "2026-12-01T09:00:00+07:00",
                    "yearsOfExperience": 0,
                    "jobLevelVI": "Thực tập sinh/Sinh viên",
                    "jobDescription": "<p>Learn microservices.</p>",
                },
                {
                    "jobId": 103,
                    "jobTitle": "Engineering Manager",
                    "companyName": "Gamma",
                    "approvedOn": "2026-12-01T10:00:00+07:00",
                    "yearsOfExperience": 7,
                    "jobLevelVI": "Trưởng phòng",
                },
            ]
        }
        jobs = vietnamworks.parse_jobs(payload, board)
        self.assertEqual(len(jobs), 3)
        self.assertEqual(jobs[0].title, "Java & Spring Boot Fresher")
        self.assertEqual(jobs[0].provenance["site_min_years"], 1.0)
        self.assertEqual(jobs[0].provenance["level_hint"], "Fresher")
        self.assertEqual(jobs[0].provenance["deadline_at"], "2026-12-20")
        self.assertIn("Build REST APIs.", jobs[0].description)
        self.assertIn("Java 17", jobs[0].description)
        self.assertIn("Paid allowance", jobs[0].description)

        self.assertEqual(jobs[1].job_url, "https://www.vietnamworks.com/backend-intern-102-jv")
        self.assertEqual(jobs[1].provenance["level_hint"], "Intern")
        self.assertEqual(jobs[1].provenance["site_min_years"], 0.0)
        self.assertEqual(jobs[2].provenance["level_hint"], "__senior__")

    def test_parse_jobs_rejects_malformed_payload(self):
        board = Board("vietnamworks", "vietnamworks", "VietnamWorks")
        with self.assertRaises(ValueError):
            vietnamworks.parse_jobs({"data": None}, board)

    def test_fetch_uses_hcmc_it_filter_and_respects_max_pages(self):
        board = Board(
            "vietnamworks",
            "vietnamworks",
            "VietnamWorks",
            options={"max_pages": 2, "max_days": None},
        )
        calls = []

        def fake_request(url, allowed_hosts, method="GET", data=None, headers=None, max_bytes=None):
            calls.append((url, allowed_hosts, method, json.loads(data.decode("utf-8"))))
            page = len(calls) - 1
            items = [
                {
                    "jobId": 1000 + i + page * 50,
                    "jobTitle": f"Developer {i}",
                    "companyName": "Acme",
                    "approvedOn": "2026-12-01T08:00:00+00:00",
                }
                for i in range(50)
            ]
            return {"data": items}

        jobs = vietnamworks.fetch(board, request_fn=fake_request, sleep=lambda _s: None)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1], {"ms.vietnamworks.com"})
        self.assertEqual(calls[0][2], "POST")
        filters = calls[0][3]["filter"]
        self.assertIn({"field": "workingLocations.cityId", "value": "29"}, filters)
        self.assertIn({"field": "groupJobFunctionsV3.groupJobFunctionV3Id", "value": "5"}, filters)
        self.assertEqual(len(jobs), 100)

    def test_fetch_keeps_still_open_jobs_approved_weeks_ago(self):
        board = Board("vietnamworks", "vietnamworks", "VietnamWorks")
        now = datetime.now(timezone.utc)
        payload = {
            "data": [
                {
                    "jobId": 201,
                    "jobTitle": "Java Fresher",
                    "companyName": "Acme",
                    "approvedOn": (now - timedelta(days=25)).isoformat(),
                    "expiredOn": (now + timedelta(days=5)).isoformat(),
                }
            ]
        }

        jobs = vietnamworks.fetch(board, request_fn=lambda *_a, **_k: payload, sleep=lambda _s: None)

        self.assertEqual([job.source_id for job in jobs], ["201"])


class TopDevProviderTests(unittest.TestCase):
    def test_parse_experiences_str_variants(self):
        self.assertEqual(topdev.parse_experiences_str("Không yêu cầu"), (0.0, False))
        self.assertEqual(topdev.parse_experiences_str("Dưới 1 năm"), (0.0, False))
        self.assertEqual(topdev.parse_experiences_str("1 - 2 năm"), (1.0, False))
        self.assertEqual(topdev.parse_experiences_str("Trên 3 năm"), (3.0, True))
        self.assertEqual(topdev.parse_experiences_str(""), (None, False))

    def test_parse_jobs_maps_provenance_and_ict_date(self):
        board = Board("topdev", "topdev", "TopDev")
        payload = {
            "data": [
                {
                    "id": 55,
                    "title": "Backend Developer (.NET)",
                    "company": {"display_name": "TopTech"},
                    "experiences_str": "Trên 2 năm",
                    "job_levels_str": "Junior",
                    "detail_url": "https://topdev.vn/detail-jobs/55",
                    "published": {"date": "01-12-2026"},
                }
            ]
        }
        jobs = topdev.parse_jobs(payload, board)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].company, "TopTech")
        self.assertEqual(jobs[0].provenance["site_min_years"], 2.0)
        self.assertTrue(jobs[0].provenance["site_strict"])
        self.assertEqual(jobs[0].provenance["level_hint"], "Junior")
        self.assertEqual(jobs[0].posted_at.year, 2026)
        self.assertEqual(jobs[0].posted_at.month, 12)

    def test_fetch_isolates_single_query_error_and_dedupes(self):
        board = Board("topdev", "topdev", "TopDev", options={"queries": ["java", "dotnet"]})

        def fake_request(url, allowed_hosts, headers=None, max_bytes=None):
            self.assertEqual(allowed_hosts, {"api.topdev.vn"})
            self.assertEqual(headers, {"Referer": "https://topdev.vn/", "Origin": "https://topdev.vn"})
            self.assertIn("region_ids=79", url)
            if "keyword=java" in url:
                raise FetchError("HTTP 503")
            return {
                "data": [
                    {
                        "id": 99,
                        "title": ".NET Fresher",
                        "company": {"display_name": "Co"},
                        "experiences_str": "Không yêu cầu",
                        "job_levels_str": "Fresher",
                        "detail_url": "https://topdev.vn/detail-jobs/99",
                        "published": {"date": "02-12-2026"},
                    }
                ]
            }

        jobs = topdev.fetch(board, request_fn=fake_request, sleep=lambda _s: None)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source_id, "99")

    def test_fetch_raises_when_all_queries_fail(self):
        board = Board("topdev", "topdev", "TopDev", options={"queries": ["java"]})
        with self.assertRaisesRegex(FetchError, "HTTP 503"):
            topdev.fetch(
                board,
                request_fn=lambda *_args, **_kwargs: (_ for _ in ()).throw(FetchError("HTTP 503")),
                sleep=lambda _s: None,
            )


class CareerLinkProviderTests(unittest.TestCase):
    def test_parse_jobs_and_fetch_with_polite_sleep(self):
        board = Board(
            "careerlink",
            "careerlink",
            "CareerLink",
            options={"queries": ["java", "backend"]},
        )
        html = """
        <div data-testid="job-results">
          <div data-testid="job-result-row">
            <a title="Java Intern &amp; Fresher" href="/tim-viec-lam/java-intern/777888">Link</a>
            <a class="cl-job-card__company" title="VinaSoft">VinaSoft</a>
            <time dateTime="2026-12-01T07:30:00Z"></time>
          </div>
        </div>
        """
        sleeps = []
        urls = []

        def fake_request(url, allowed_hosts, max_bytes=None):
            self.assertEqual(allowed_hosts, {"www.careerlink.vn"})
            urls.append(url)
            return html

        jobs = careerlink.fetch(board, request_fn=fake_request, sleep=sleeps.append)
        self.assertEqual(len(urls), 2)
        self.assertEqual(sleeps, [1.0])
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source_id, "777888")
        self.assertEqual(jobs[0].title, "Java Intern & Fresher")
        self.assertEqual(jobs[0].company, "VinaSoft")
        self.assertEqual(jobs[0].job_url, "https://www.careerlink.vn/tim-viec-lam/java-intern/777888")

    def test_parse_jobs_skips_open_in_new_tab_button_title(self):
        board = Board("careerlink", "careerlink", "CareerLink")
        html = """
        <div data-testid="job-results">
          <div data-testid="job-result-row">
            <a aria-label="Mở trong tab mới" class="icon" data-testid="job-row-new-tab"
               href="/tim-viec-lam/junior-java-developer/3716132" rel="noopener" target="_blank"
               title="Mở trong tab mới"><svg></svg></a>
            <a class="name" rel="noopener" target="_blank" title="Junior Java Developer"
               data-split-view-job="3716132" href="/tim-viec-lam/junior-java-developer/3716132">Junior Java Developer</a>
            <time dateTime="2026-12-31T07:30:00Z"></time>
          </div>
        </div>
        """

        jobs = careerlink.parse_jobs(html, board)

        self.assertEqual(
            [(job.source_id, job.title) for job in jobs],
            [("3716132", "Junior Java Developer")],
        )

    def test_fetch_stops_when_throttled_empty_shell(self):
        board = Board("careerlink", "careerlink", "CareerLink", options={"queries": ["java", "backend"]})
        calls = []

        def fake_request(url, allowed_hosts, max_bytes=None):
            calls.append(url)
            return "<html><body>Please wait</body></html>"

        jobs = careerlink.fetch(board, request_fn=fake_request, sleep=lambda _s: None)
        self.assertEqual(jobs, [])
        self.assertEqual(len(calls), 1)


class ITviecProviderTests(unittest.TestCase):
    def test_parse_cards_and_403_propagates_without_proxy(self):
        board = Board("itviec", "itviec", "ITviec", options={"queries": ["java-intern"]})
        html = """
        <div class='job-card py-3' data-search--job-selection-job-slug-value='java-intern-abc'>
          <h3>Java Intern</h3>
          <a class='text-rich-grey' href='/companies/abc'>ABC Corp</a>
          <span>Posted 2 days ago</span>
        </div>
        """
        now = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
        jobs = itviec.parse_cards(html, board, now=now)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source_id, "java-intern-abc")
        self.assertEqual(jobs[0].company, "ABC Corp")
        self.assertEqual(jobs[0].job_url, "https://itviec.com/it-jobs/java-intern-abc")
        self.assertEqual(jobs[0].posted_at.day, 30)

        def blocked_request(url, allowed_hosts, max_bytes=None):
            self.assertEqual(allowed_hosts, {"itviec.com"})
            self.assertTrue(url.startswith("https://itviec.com/it-jobs/"))
            raise FetchError("HTTP 403 from itviec.com")

        with self.assertRaisesRegex(FetchError, "403"):
            itviec.fetch(board, request_fn=blocked_request, sleep=lambda _s: None)


class YboxProviderTests(unittest.TestCase):
    def test_parse_jobs_extracts_initial_state_all_buckets(self):
        board = Board("ybox", "ybox", "Ybox")
        state = {
            "app": {
                "initialPosts": {
                    "NewestPosts": {
                        "edges": [
                            {
                                "_id": "abc1",
                                "title": "[HCM] FPT Software Tuyển Dụng Java Intern {2026}",
                                "publishedAt": "2026-12-01T10:00:00.000Z",
                            }
                        ]
                    },
                    "HighlightPosts": {
                        "edges": [
                            {
                                "_id": "abc2",
                                "title": "[HN] Công Ty Viettel Tuyển Backend Fresher",
                                "publishedAt": "2026-12-01T11:00:00.000Z",
                            }
                        ]
                    },
                    "SelectivePosts": {
                        "edges": [
                            {
                                "_id": "abc1",
                                "title": "[HCM] FPT Software Tuyển Dụng Java Intern {2026}",
                                "publishedAt": "2026-12-01T10:00:00.000Z",
                            }
                        ]
                    },
                }
            }
        }
        html = f"<html><script>window.__INITIAL_STATE__ = {json.dumps(state)};</script></html>"
        jobs = ybox.fetch(board, request_fn=lambda url, hosts, **_: html)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0].company, "FPT Software")
        self.assertEqual(jobs[0].location, "Ho Chi Minh City")
        self.assertEqual(jobs[0].job_url, "https://ybox.vn/tuyen-dung/job-abc1")
        self.assertEqual(jobs[1].company, "Công Ty Viettel")
        self.assertEqual(jobs[1].location, "Hanoi")

    def test_missing_initial_state_raises_value_error(self):
        board = Board("ybox", "ybox", "Ybox")
        with self.assertRaisesRegex(ValueError, "__INITIAL_STATE__"):
            ybox.parse_jobs("<html><body>Blocked</body></html>", board)

    @staticmethod
    def _nextjs_page(*chunks):
        scripts = "".join(
            f"<script>self.__next_f.push([1,{json.dumps(chunk, ensure_ascii=False)}])</script>"
            for chunk in chunks
        )
        return f"<html><body>{scripts}</body></html>"

    def test_parse_jobs_reads_nextjs_posts_split_across_chunks(self):
        board = Board("ybox", "ybox", "Ybox")
        java_post = (
            '{"_id":"6b362e91d670c48e393d42ef","title":"[HCM] FPT Software Tuyển Dụng Java Intern \\"2027\\"",'
            '"link":null,"publishedAt":"2026-12-31T03:10:00.000Z",'
            '"publisher":{"_id":"68d257273a93590e7f09a99e","username":"hr"}}'
        )
        backend_post = (
            '{"_id":"6b335456b815e09716f16514","title":"[HN] Công Ty Viettel Tuyển Backend Fresher",'
            '"publishedAt":"2026-12-30T03:10:00.000Z"}'
        )
        payload = (
            f'5:["$","$L1f",null,{{"NewestPosts":{{"edges":[{java_post},{backend_post}]}},'
            f'"HighlightPosts":{{"edges":[{java_post}]}}}}]\n'
        )
        cut = payload.index("Java Intern")

        jobs = ybox.parse_jobs(self._nextjs_page(payload[:cut], payload[cut:]), board)

        self.assertEqual(
            [(job.source_id, job.title, job.company, job.location) for job in jobs],
            [
                (
                    "6b362e91d670c48e393d42ef",
                    '[HCM] FPT Software Tuyển Dụng Java Intern "2027"',
                    "FPT Software",
                    "Ho Chi Minh City",
                ),
                (
                    "6b335456b815e09716f16514",
                    "[HN] Công Ty Viettel Tuyển Backend Fresher",
                    "Công Ty Viettel",
                    "Hanoi",
                ),
            ],
        )
        self.assertEqual(jobs[0].posted_at, datetime(2026, 12, 31, 3, 10, tzinfo=timezone.utc))

    def test_nextjs_promoted_post_date_string_is_parsed(self):
        board = Board("ybox", "ybox", "Ybox")
        payload = (
            '5:[{"_id":"6b335456b815e09716f16514","title":"[HCM] Honda Tuyển Dụng IT Fresher",'
            '"publishedAt":"Tue Dec 29 2026 13:33:58 GMT+0700 (Indochina Time)"}]\n'
        )

        jobs = ybox.parse_jobs(self._nextjs_page(payload), board)

        self.assertEqual(jobs[0].posted_at, datetime(2026, 12, 29, 6, 33, 58, tzinfo=timezone.utc))

    def test_nextjs_page_without_posts_raises_value_error(self):
        board = Board("ybox", "ybox", "Ybox")
        with self.assertRaisesRegex(ValueError, "no posts"):
            ybox.parse_jobs(self._nextjs_page('0:{"buildId":"abc"}\n'), board)


class UniversitiesProviderTests(unittest.TestCase):
    def test_uit_forum_hydrates_topic_descriptions_and_tolerates_topic_error(self):
        board = Board("uit_forum", "uit-forum", "UIT Forum", options={"max_pages": 1, "max_topic_fetches": 2})

        def fake_request(url, allowed_hosts, max_bytes=None):
            self.assertEqual(allowed_hosts, {"forum.uit.edu.vn"})
            if url.endswith("/32.json"):
                return {
                    "topic_list": {
                        "topics": [
                            {"id": 1, "slug": "pinned", "title": "Pinned", "pinned": True, "created_at": "2026-12-01T00:00:00Z"},
                            {"id": 200, "slug": "java-intern", "title": "Tuyển Java Intern", "pinned": False, "created_at": "2026-12-01T08:00:00Z"},
                            {"id": 201, "slug": "net-fresher", "title": "Tuyển .NET Fresher", "pinned": False, "created_at": "2026-12-01T07:00:00Z"},
                        ]
                    }
                }
            if url.endswith("/t/200.json"):
                return {"post_stream": {"posts": [{"cooked": "<p>Fresher welcome, 0-1 năm kinh nghiệm</p>"}]}}
            if url.endswith("/t/201.json"):
                raise FetchError("HTTP 404")
            raise AssertionError(f"Unexpected URL {url}")

        jobs = universities.fetch_uit_forum(board, request_fn=fake_request, sleep=lambda _s: None)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0].source_id, "200")
        self.assertIn("Fresher welcome", jobs[0].description)
        self.assertEqual(jobs[1].source_id, "201")
        self.assertEqual(jobs[1].description, "")

    def test_fit_hcmus_multipart_post_and_html_strip(self):
        board = Board("fit_hcmus", "fit-hcmus", "FIT HCMUS")
        captured = {}

        def fake_request(url, allowed_hosts, method="GET", data=None, headers=None, timeout=None, max_bytes=None):
            captured.update({"url": url, "hosts": allowed_hosts, "method": method, "data": data, "headers": headers})
            payload = {
                "Status": "OK",
                "Results": {
                    "Posts": [
                        {
                            "PostID": 88,
                            "PostTitle": "Thực tập sinh .NET",
                            "PostDetailsUrl": "/vn/Default.aspx?tabid=265&id=88",
                            "LastUpdate": "2026-12-01T14:30:00",
                        }
                    ]
                },
            }
            return "\ufeff" + json.dumps(payload) + "<div>ignored</div>"

        jobs = universities.fetch_fit_hcmus(board, request_fn=fake_request)
        self.assertEqual(captured["hosts"], {"www.fit.hcmus.edu.vn"})
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["headers"]["X-OFFICIAL-REQUEST"], "TRUE")
        self.assertIn(b'name="action"\r\n\r\ngetPosts', captured["data"])
        self.assertIn(b'"CategoryId": 9', captured["data"])
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].source_id, "88")
        self.assertEqual(jobs[0].job_url, "https://www.fit.hcmus.edu.vn/vn/Default.aspx?tabid=265&id=88")

    def test_hcmute_port_8443_and_hcm_filter(self):
        board = Board("hcmute", "hcmute", "HCMUTE Career Hub")

        def fake_request(url, allowed_hosts, headers=None, timeout=None, max_bytes=None, allowed_ports=None):
            self.assertEqual(allowed_hosts, {"api.hcmute.edu.vn"})
            self.assertEqual(allowed_ports, {8443})
            return {
                "content": [
                    {
                        "id": 10,
                        "tenCongViec": "Lập trình viên Java",
                        "ngayDang": "2026-12-01T05:00:00Z",
                        "ngayHetHan": "2026-12-25T17:00:00Z",
                        "noiLamViec": {"tinhThanh": {"tenTinhThanh": "TP. Hồ Chí Minh"}},
                        "nhaTuyenDung": {"tenCongTy": "SPKT Soft"},
                        "moTaCongViec": "<p>Phát triển backend</p>",
                        "yeuCauCongViec": "<p>Không yêu cầu kinh nghiệm</p>",
                    },
                    {
                        "id": 12,
                        "tenCongViec": "Thực tập .NET",
                        "ngayDang": "2026-12-01T05:00:00Z",
                        "hanNopHoSo": "2026-12-30T10:00:00+07:00",
                        "noiLamViec": {"tinhThanh": {"tenTinhThanh": "TP. Hồ Chí Minh"}},
                        "nhaTuyenDung": {"tenCongTy": "HCMUTE Lab"},
                    },
                    {
                        "id": 11,
                        "tenCongViec": "Kỹ sư Hà Nội",
                        "ngayDang": "2026-12-01T05:00:00Z",
                        "noiLamViec": {"tinhThanh": {"tenTinhThanh": "Hà Nội"}},
                    },
                ]
            }

        jobs = universities.fetch_hcmute(board, request_fn=fake_request)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0].source_id, "10")
        self.assertEqual(jobs[0].company, "SPKT Soft")
        self.assertEqual(jobs[0].provenance["deadline_at"], "2026-12-25")
        self.assertIn("Phát triển backend", jobs[0].description)
        self.assertIn("Không yêu cầu kinh nghiệm", jobs[0].description)
        self.assertEqual(jobs[1].source_id, "12")
        self.assertEqual(jobs[1].provenance["deadline_at"], "2026-12-30")

    def test_hcmute_real_http_allows_port_8443(self):
        from job_radar.http import request_json

        board = Board("hcmute", "hcmute", "HCMUTE Career Hub")
        payload = json.dumps(
            {
                "content": [
                    {
                        "id": 22,
                        "tenCongViec": "Software Intern",
                        "ngayDang": "2026-12-01T05:00:00Z",
                        "noiLamViec": {"tinhThanh": {"tenTinhThanh": "TP. Hồ Chí Minh"}},
                        "nhaTuyenDungSoLuoc": {"tenCongTy": "HCMUTE Partner"},
                    }
                ]
            }
        ).encode("utf-8")

        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self, _size=-1):
                return payload

        jobs = universities.fetch_hcmute(
            board,
            request_fn=lambda url, hosts, **kw: request_json(
                url, hosts, opener=lambda *_a, **_k: FakeResponse(), **kw
            ),
        )
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].company, "HCMUTE Partner")


class JobSpyPluginTests(unittest.TestCase):
    def test_missing_jobspy_raises_helpful_runtime_error(self):
        board = Board("jobspy", "indeed", "JobSpy (indeed)")
        real_import = builtins.__import__

        def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "jobspy" or name.startswith("jobspy."):
                raise ImportError("No module named 'jobspy'")
            return real_import(name, globals, locals, fromlist, level)

        with patch.dict(sys.modules, {"jobspy": None}):
            with patch.object(builtins, "__import__", side_effect=fake_import):
                with self.assertRaisesRegex(RuntimeError, r"pip install -e '\.\[jobspy\]'"):
                    jobspy_plugin.fetch(board)

    def test_fetch_maps_dataframe_validates_https_dedupes_and_isolates_errors(self):
        board = Board(
            "jobspy",
            "linkedin",
            "JobSpy (linkedin)",
            optional=True,
            options={
                "site": "linkedin",
                "queries": ["software engineer intern", "fresher developer"],
                "location": "Ho Chi Minh City, Vietnam",
                "results_wanted": 10,
                "hours_old": 72,
                "country_indeed": "Vietnam",
            },
        )
        calls = []

        def fake_scrape(**kwargs):
            calls.append(kwargs)
            if kwargs["search_term"] == "software engineer intern":
                raise RuntimeError("LinkedIn 429 rate limit")
            df = pd.DataFrame(
                [
                    {
                        "id": "li-1",
                        "title": "Software Engineer Intern",
                        "company": "Acme",
                        "location": "Ho Chi Minh City, Vietnam",
                        "is_remote": False,
                        "date_posted": datetime(2026, 12, 1).date(),
                        "job_url": "https://www.linkedin.com/jobs/view/1",
                        "job_url_direct": "http://insecure.example.com/apply",
                        "description": "Fresh graduates welcome.",
                        "job_type": "internship",
                    },
                    {
                        "id": "li-1-dup",
                        "title": "Software Engineer Intern",
                        "company": "Acme",
                        "location": "Ho Chi Minh City, Vietnam",
                        "is_remote": float("nan"),
                        "date_posted": pd.NaT,
                        "job_url": "https://www.linkedin.com/jobs/view/1",
                        "job_url_direct": None,
                        "description": float("nan"),
                    },
                    {
                        "id": "li-2",
                        "title": "Fresher Backend",
                        "company": float("nan"),
                        "location": "Ho Chi Minh City",
                        "is_remote": True,
                        "date_posted": "2026-12-01",
                        "job_url": "http://plain-http.example.com/job/2",
                        "job_url_direct": None,
                        "description": "<p>Java &amp; Spring</p>",
                    },
                ]
            )
            return df

        jobs = jobspy_plugin.fetch(board, scrape_fn=fake_scrape, sleep=lambda _s: None)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("proxies", calls[0])
        self.assertFalse(calls[0]["linkedin_fetch_description"])
        self.assertEqual(calls[0]["site_name"], ["linkedin"])
        self.assertEqual(calls[0]["country_indeed"], "Vietnam")

        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0].job_url, "https://www.linkedin.com/jobs/view/1")
        self.assertEqual(jobs[0].apply_url, "https://www.linkedin.com/jobs/view/1")
        self.assertFalse(jobs[0].remote)
        self.assertEqual(jobs[0].posted_at.tzinfo, timezone.utc)

        self.assertIsNone(jobs[1].job_url)
        self.assertEqual(jobs[1].company, "N/A")
        self.assertTrue(jobs[1].remote)
        self.assertEqual(jobs[1].description, "Java & Spring")

    def test_all_queries_failing_raises_runtime_error(self):
        board = Board(
            "jobspy",
            "indeed",
            "JobSpy (indeed)",
            options={"queries": ["q1", "q2"]},
        )

        def fail_scrape(**_kwargs):
            raise RuntimeError("blocked")

        with self.assertRaisesRegex(RuntimeError, "JobSpy \\(indeed\\) failed"):
            jobspy_plugin.fetch(board, scrape_fn=fail_scrape, sleep=lambda _s: None)

    def test_linkedin_fetch_description_respects_board_option(self):
        board = Board(
            "jobspy",
            "linkedin",
            "JobSpy (linkedin)",
            options={"site": "linkedin", "queries": ["intern"], "linkedin_fetch_description": True},
        )
        seen = []

        def fake_scrape(**kwargs):
            seen.append(kwargs)
            return pd.DataFrame([])

        jobs = jobspy_plugin.fetch(board, scrape_fn=fake_scrape, sleep=lambda _s: None)
        self.assertEqual(jobs, [])
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0]["linkedin_fetch_description"])


if __name__ == "__main__":
    unittest.main()
