try:
    import _support
except ImportError:
    from tests import _support

import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from job_radar.config import ConfigError, load_boards, load_dotenv, load_profile, load_sources
from job_radar.http import FetchError, request_json, request_text
from job_radar.models import Job
from job_radar.scoring import score_job


class ConfigTests(unittest.TestCase):
    def test_example_config_validates(self):
        profile = load_profile(_support.ROOT / "config" / "profile.example.json")
        self.assertTrue(profile["skills"])
        self.assertEqual(profile["max_min_years"], 2)
        self.assertEqual(profile["max_age_days_board"], 21)
        self.assertEqual(profile["max_age_days_university"], 30)
        self.assertEqual(profile["soft_exclude_levels"], [])
        boards = load_boards(_support.ROOT / "config" / "boards.example.json")
        self.assertEqual(boards[0].provider, "greenhouse")

    def test_invalid_slug_and_empty_board_list(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "boards.json"
            path.write_text('{"boards":[{"provider":"lever","slug":"../bad","company":"X"}]}')
            with self.assertRaises(ConfigError):
                load_boards(path)
            path.write_text('{"boards":[]}')
            self.assertEqual(load_boards(path), [])

    def test_load_dotenv_parses_quotes_comments_and_respects_existing(self):
        with TemporaryDirectory() as directory:
            env_path = Path(directory) / ".env"
            env_path.write_text(
                "# comment\n"
                "\n"
                "TEST_DOTENV_A=\"quoted value\"\n"
                "TEST_DOTENV_B='single'\n"
                "export TEST_DOTENV_C=plain_val # inline comment\n"
                "TEST_DOTENV_EXISTING=from_file\n",
                encoding="utf-8",
            )
            keys = ("TEST_DOTENV_A", "TEST_DOTENV_B", "TEST_DOTENV_C", "TEST_DOTENV_EXISTING")
            saved = {k: os.environ.get(k) for k in keys}
            try:
                for k in keys:
                    os.environ.pop(k, None)
                os.environ["TEST_DOTENV_EXISTING"] = "already_set"
                load_dotenv(env_path)
                self.assertEqual(os.environ.get("TEST_DOTENV_A"), "quoted value")
                self.assertEqual(os.environ.get("TEST_DOTENV_B"), "single")
                self.assertEqual(os.environ.get("TEST_DOTENV_C"), "plain_val")
                self.assertEqual(os.environ.get("TEST_DOTENV_EXISTING"), "already_set")
                load_dotenv(Path(directory) / "missing.env")
            finally:
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

    def test_load_sources_unified_providers_options_and_jobspy_expansion(self):
        payload = {
            "ats": [
                {"provider": "greenhouse", "slug": "opswat", "company": "OPSWAT"},
                {
                    "provider": "workday",
                    "slug": "NAB_Careers",
                    "company": "NAB Vietnam",
                    "host": "nab.wd3.myworkdayjobs.com",
                    "tenant": "nab",
                    "site": "NAB_Careers",
                },
                {
                    "provider": "oracle_cloud",
                    "slug": "CX_3",
                    "company": "ELCA Vietnam",
                    "host": "iaaras.fa.ocs.oraclecloud.com",
                },
                {
                    "provider": "smartrecruiters",
                    "slug": "Grab",
                    "company": "Grab",
                    "country": "vn",
                    "enabled": False,
                },
            ],
            "company_careers": [
                {"provider": "momo", "slug": "momo", "company": "MoMo"},
                {"provider": "netcompany", "slug": "netcompany", "company": "Netcompany"},
                {"provider": "qtsc", "slug": "qtsc", "company": "QTSC"},
            ],
            "vn_boards": [
                {"provider": "vietnamworks", "slug": "vietnamworks", "company": "VietnamWorks", "city_id": 29},
                {"provider": "topdev", "slug": "topdev", "company": "TopDev", "region_id": 79},
                {"provider": "careerlink", "slug": "careerlink", "company": "CareerLink"},
                {"provider": "itviec", "slug": "itviec", "company": "ITviec", "optional": True},
                {"provider": "ybox", "slug": "ybox", "company": "Ybox", "optional": True},
            ],
            "universities": [
                {"provider": "uit_forum", "slug": "uit_forum", "company": "UIT Forum"},
                {"provider": "fit_hcmus", "slug": "fit_hcmus", "company": "FIT HCMUS"},
                {"provider": "hcmute", "slug": "hcmute", "company": "HCMUTE"},
            ],
            "jobspy": {
                "enabled": True,
                "optional": True,
                "sites": ["indeed", "linkedin"],
                "queries": ["software engineer intern"],
                "country_indeed": "Vietnam",
            },
            "manual_links": [{"name": "HCMIU", "url": "https://hcmiu.edu.vn"}],
        }
        with TemporaryDirectory() as directory:
            path = Path(directory) / "sources.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            boards, manual = load_sources(path)
            self.assertEqual(len(boards), 16)
            self.assertEqual(manual, [{"name": "HCMIU", "url": "https://hcmiu.edu.vn"}])
            wd = next(b for b in boards if b.provider == "workday")
            self.assertEqual(wd.options["host"], "nab.wd3.myworkdayjobs.com")
            self.assertEqual(wd.options["tenant"], "nab")
            self.assertEqual(wd.options["site"], "NAB_Careers")
            itv = next(b for b in boards if b.provider == "itviec")
            self.assertTrue(itv.optional)
            js_boards = [b for b in boards if b.provider == "jobspy"]
            self.assertEqual([b.slug for b in js_boards], ["indeed", "linkedin"])
            self.assertEqual([b.company for b in js_boards], ["JobSpy (indeed)", "JobSpy (linkedin)"])
            self.assertTrue(all(b.optional for b in js_boards))
            self.assertEqual(js_boards[0].options["queries"], ["software engineer intern"])

            payload["jobspy"]["enabled"] = False
            path.write_text(json.dumps(payload), encoding="utf-8")
            boards_no_js, _ = load_sources(path)
            self.assertFalse(any(b.provider == "jobspy" for b in boards_no_js))

    def test_duplicate_board_and_profile_validation(self):
        with TemporaryDirectory() as directory:
            src = Path(directory) / "sources.json"
            src.write_text(
                json.dumps(
                    {
                        "ats": [
                            {"provider": "lever", "slug": "Acme", "company": "Acme 1"},
                            {"provider": "lever", "slug": "acme", "company": "Acme 2"},
                        ]
                    }
                )
            )
            with self.assertRaises(ConfigError):
                load_sources(src)

            prof = Path(directory) / "profile.json"
            prof.write_text(
                json.dumps(
                    {
                        "target_roles": ["backend"],
                        "levels": ["intern"],
                        "skills": ["python"],
                        "locations": ["hcm"],
                        "exclude_titles": ["director"],
                        "max_min_years": -1,
                    }
                )
            )
            with self.assertRaises(ConfigError):
                load_profile(prof)


class HttpAllowlistTests(unittest.TestCase):
    def test_suffix_host_and_custom_port_allowlist_and_request_text(self):
        opener = Mock()
        with self.assertRaises(FetchError):
            request_json("https://evilmyworkdayjobs.com/jobs", {".myworkdayjobs.com"}, opener=opener)
        with self.assertRaises(FetchError):
            request_json("https://api.hcmute.edu.vn:8443/jobs", {"api.hcmute.edu.vn"}, opener=opener)
        with self.assertRaises(FetchError):
            request_json(
                "https://api.hcmute.edu.vn:8080/jobs",
                {"api.hcmute.edu.vn"},
                allowed_ports={8443},
                opener=opener,
            )
        opener.assert_not_called()

        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=None)
        response.read.return_value = b"<html>Xin chao</html>"
        text = request_text(
            "https://nab.wd3.myworkdayjobs.com/en-US/NAB_Careers",
            {".myworkdayjobs.com"},
            opener=lambda *_args, **_kwargs: response,
        )
        self.assertEqual(text, "<html>Xin chao</html>")

        json_resp = Mock()
        json_resp.__enter__ = Mock(return_value=json_resp)
        json_resp.__exit__ = Mock(return_value=None)
        json_resp.read.return_value = b'{"ok": true}'
        data = request_json(
            "https://api.hcmute.edu.vn:8443/viec-lam",
            {"api.hcmute.edu.vn"},
            allowed_ports={8443},
            opener=lambda *_args, **_kwargs: json_resp,
        )
        self.assertEqual(data, {"ok": True})


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.profile = load_profile(_support.ROOT / "config" / "profile.example.json")
        self.now = datetime(2026, 11, 30, tzinfo=timezone.utc)

    def test_matching_explains_components_and_score(self):
        job = Job(
            provider="demo",
            board_slug="board",
            source_id="1",
            company="Example",
            title="Junior Python Backend Engineer",
            location="Remote - Vietnam",
            remote=True,
            posted_at=self.now,
            description="Python SQL REST API testing",
        )
        result = score_job(job, self.profile, self.now)
        self.assertEqual(result.score, 95)
        self.assertEqual(result.components["skills"], 80)
        self.assertEqual(result.tier, "tier1")
        self.assertTrue(any(reason.startswith("role:") for reason in result.reasons))

    def test_exclusion_and_missing_evidence(self):
        excluded = Job("x", "b", "1", "Co", "Senior Backend Engineer")
        self.assertEqual(score_job(excluded, self.profile, self.now).disposition, "excluded")

        unknown = Job("x", "b", "2", "Co", "Engineer")
        result = score_job(unknown, self.profile, self.now)
        self.assertIsNone(result.score)
        self.assertEqual(result.disposition, "unknown")

    def test_explicit_role_and_location_exclusions_are_hard_exclusions(self):
        profile = dict(self.profile)
        profile["exclude_roles"] = ["support"]
        profile["exclude_locations"] = ["outside Vietnam"]
        role = Job("x", "b", "4", "Co", "IT Support Engineer")
        location = Job("x", "b", "5", "Co", "Junior Backend Engineer", location="Outside Vietnam")
        self.assertEqual(score_job(role, profile, self.now).disposition, "excluded")
        self.assertEqual(score_job(location, profile, self.now).disposition, "excluded")

    def test_on_site_location_outside_profile_is_hard_excluded(self):
        job = Job(
            "x", "b", "6", "Co", "Junior Backend Engineer",
            location="Singapore", remote=False,
        )
        self.assertEqual(score_job(job, self.profile, self.now).disposition, "excluded")

    def test_unavailable_description_does_not_invent_skill_mismatch(self):
        job = Job("x", "b", "3", "Co", "Junior Backend Engineer", location="Unknown")
        result = score_job(job, self.profile, self.now)
        self.assertIsNone(result.components["skills"])
        self.assertEqual(result.experience_label, "Chưa đọc được JD")

    def test_whole_word_matching_and_soft_exclude_levels(self):
        profile = dict(self.profile)
        profile["target_roles"] = ["software engineer", "java"]
        profile["skills"] = ["java", "sql"]
        profile["exclude_roles"] = ["data engineer"]
        profile["soft_exclude_levels"] = ["middle"]

        intl = Job("x", "b", "10", "Co", "International Sales Analyst", location="Ho Chi Minh City")
        self.assertNotEqual(score_job(intl, profile, self.now).components["level"], 100)

        js_job = Job(
            "x", "b", "11", "Co", "Junior JavaScript Developer",
            location="Ho Chi Minh City",
            description="JavaScript React SQL",
        )
        js_res = score_job(js_job, profile, self.now)
        self.assertIsNone(js_res.components["role"])
        self.assertEqual(js_res.components["skills"], 50)

        data_job = Job("x", "b", "12", "Co", "Data Engineer Intern", location="Ho Chi Minh City")
        self.assertEqual(score_job(data_job, profile, self.now).disposition, "excluded")

        mid_job = Job("x", "b", "13", "Co", "Middle Java Engineer", location="Ho Chi Minh City")
        self.assertEqual(score_job(mid_job, profile, self.now).disposition, "excluded")

        jr_mid_job = Job("x", "b", "14", "Co", "Junior / Middle Java Engineer", location="Ho Chi Minh City")
        self.assertEqual(score_job(jr_mid_job, profile, self.now).disposition, "matched")

    def test_location_hcmc_vs_hanoi_and_generic_vietnam(self):
        profile = dict(self.profile)
        profile["locations"] = ["ho chi minh", "hcmc", "remote"]
        profile["exclude_locations"] = ["hanoi", "ha noi", "da nang"]

        hanoi = Job("x", "b", "20", "Co", "Junior Backend Engineer", location="Hanoi, Vietnam")
        self.assertEqual(score_job(hanoi, profile, self.now).disposition, "excluded")

        both = Job("x", "b", "21", "Co", "Junior Backend Engineer", location="Ho Chi Minh / Hanoi, Vietnam", remote=False)
        self.assertEqual(score_job(both, profile, self.now).disposition, "matched")

        hanoi_remote = Job("x", "b", "22", "Co", "Junior Backend Engineer", location="Hanoi, Vietnam", remote=True)
        self.assertEqual(score_job(hanoi_remote, profile, self.now).disposition, "matched")

        generic_vn = Job("x", "b", "23", "Co", "Junior Backend Engineer", location="Vietnam", remote=False)
        self.assertEqual(score_job(generic_vn, profile, self.now).disposition, "matched")

    def test_experience_filtering_rules_and_site_provenance(self):
        kept_descriptions = [
            "0-3 years of experience in backend development",
            "1-3 năm kinh nghiệm lập trình",
            "2-3 years of experience with Python",
            "Kinh nghiệm: dưới 3 năm",
            "3 years preferred; fresh graduates welcome",
        ]
        for i, desc in enumerate(kept_descriptions):
            with self.subTest(desc=desc):
                job = Job(
                    "x", "b", f"k-{i}", "Co", "Software Engineer",
                    location="Ho Chi Minh City", posted_at=self.now, description=desc,
                )
                res = score_job(job, self.profile, self.now)
                self.assertNotEqual(res.disposition, "excluded_experience")

        excluded_job = Job(
            "x", "b", "e-1", "Co", "Software Engineer",
            location="Ho Chi Minh City", posted_at=self.now,
            description="3+ years required for this backend role",
        )
        res_ex = score_job(excluded_job, self.profile, self.now)
        self.assertEqual(res_ex.disposition, "excluded_experience")
        self.assertEqual(res_ex.tier, "excluded")

        strict_job = Job(
            "x", "b", "e-2", "Co", "Software Engineer",
            location="Ho Chi Minh City", posted_at=self.now,
            description="Trên 2 năm kinh nghiệm Python",
        )
        self.assertEqual(score_job(strict_job, self.profile, self.now).disposition, "excluded_experience")

        site_excluded = Job(
            "vietnamworks", "vnw", "e-3", "Co", "Software Engineer",
            location="Ho Chi Minh City", posted_at=self.now,
            provenance={"site_min_years": 3, "site_strict": False},
        )
        self.assertEqual(score_job(site_excluded, self.profile, self.now).disposition, "excluded_experience")

    def test_tiering_flags_and_experience_labels(self):
        tier1_via_jd = Job(
            "momo", "momo", "t1", "MoMo", "Software Engineer",
            location="Ho Chi Minh City", posted_at=self.now,
            description="Paid internship with return offer. Python SQL.",
            provenance={"is_momo_talent": True},
        )
        r1 = score_job(tier1_via_jd, self.profile, self.now)
        self.assertEqual(r1.disposition, "matched")
        self.assertEqual(r1.tier, "tier1")
        self.assertEqual(set(r1.flags), {"convert", "paid", "talent_program"})

        tier1_via_hint = Job(
            "topdev", "td", "t1h", "Corp", "Backend Developer",
            location="Ho Chi Minh City", posted_at=self.now,
            provenance={"level_hint": "Fresher", "site_min_years": 1},
        )
        r1h = score_job(tier1_via_hint, self.profile, self.now)
        self.assertEqual(r1h.disposition, "matched")
        self.assertEqual(r1h.tier, "tier1")
        self.assertEqual(r1h.experience_label, "≥ 1 năm")

        tier2_review = Job(
            "workday", "nab", "t2", "NAB", "Software Engineer",
            location="Ho Chi Minh City, Vietnam", posted_at=self.now,
            description="Build microservices in Python and SQL.",
        )
        r2 = score_job(tier2_review, self.profile, self.now)
        self.assertEqual(r2.disposition, "review_jd")
        self.assertEqual(r2.tier, "tier2")
        self.assertEqual(r2.experience_label, "Không ghi số năm")

        invalid_loc = Job(
            "x", "b", "t2-bad", "Co", "Software Engineer",
            location="Tokyo, Japan", posted_at=self.now,
            description="Build microservices.",
        )
        self.assertEqual(score_job(invalid_loc, self.profile, self.now).disposition, "low_fit")

    def test_unknown_role_not_promoted_to_tier1_and_vietnamese_diacritics_location(self):
        profile = dict(self.profile)
        profile["locations"] = ["ho chi minh", "hcmc", "remote"]
        profile["exclude_locations"] = ["ha noi", "hanoi", "da nang"]

        non_tech_intern = Job(
            "topdev", "td", "hr-1", "Co", "Accounting Intern",
            location="Ho Chi Minh City", posted_at=self.now,
            description="Prepare invoices and accounting reports.",
        )
        hr_res = score_job(non_tech_intern, profile, self.now)
        self.assertIsNone(hr_res.components["role"])
        self.assertEqual(hr_res.disposition, "low_fit")
        self.assertNotEqual(hr_res.tier, "tier1")

        momo_multi_city = Job(
            "momo", "momo", "mm-1", "MoMo", "Trainee - Software Engineering",
            location="Hồ Chí Minh,Hà Nội,Đà Nẵng", posted_at=self.now,
            description="MoMo Talent program (fresher / trainee / student friendly).",
            provenance={"is_momo_talent": True},
        )
        momo_res = score_job(momo_multi_city, profile, self.now)
        self.assertEqual(momo_res.disposition, "matched")
        self.assertEqual(momo_res.tier, "tier1")
        self.assertEqual(momo_res.components["location"], 100)

        momo_ops = Job(
            "momo", "momo", "mm-2", "MoMo", "Operations Engineering",
            location="Hồ Chí Minh", posted_at=self.now,
            description="MoMo Talent program.",
            provenance={"is_momo_talent": True},
        )
        ops_res = score_job(momo_ops, profile, self.now)
        self.assertEqual(ops_res.disposition, "matched")
        self.assertEqual(ops_res.tier, "tier1")

        hanoi_only = Job(
            "x", "b", "hn-1", "Co", "Junior Backend Engineer",
            location="Hà Nội", posted_at=self.now,
        )
        self.assertEqual(score_job(hanoi_only, profile, self.now).disposition, "excluded")

    def test_deadline_and_source_aware_expiry_rules(self):
        now = datetime(2026, 12, 3, 5, 0, tzinfo=timezone.utc)  # 12:00 ICT on 2026-12-03

        expired_jd = Job(
            "uit_forum", "uit", "exp-1", "Co", "Backend Intern",
            location="Ho Chi Minh City", posted_at=now - timedelta(days=5),
            description="Python SQL. Hạn nộp: 01/12/2026",
        )
        r_exp_jd = score_job(expired_jd, self.profile, now)
        self.assertEqual(r_exp_jd.disposition, "expired")
        self.assertEqual(r_exp_jd.tier, "excluded")
        self.assertEqual(r_exp_jd.deadline_at, "2026-12-01")
        self.assertEqual(r_exp_jd.deadline_label, "ĐÃ HẾT HẠN (01/12)")

        expired_prov = Job(
            "oracle_cloud", "CX_3", "exp-2", "ELCA", "Junior Backend Engineer",
            location="Ho Chi Minh City", posted_at=now - timedelta(days=2),
            provenance={"deadline_at": "2026-12-02"},
        )
        r_exp_prov = score_job(expired_prov, self.profile, now)
        self.assertEqual(r_exp_prov.disposition, "expired")
        self.assertEqual(r_exp_prov.deadline_at, "2026-12-02")

        old_board = Job(
            "vietnamworks", "vnw", "exp-3", "Co", "Junior Backend Engineer",
            location="Ho Chi Minh City", posted_at=now - timedelta(days=22),
            description="Python SQL",
        )
        self.assertEqual(score_job(old_board, self.profile, now).disposition, "expired")

        old_uni = Job(
            "uit_forum", "uit", "exp-4", "Co", "Backend Intern",
            location="Ho Chi Minh City", posted_at=now - timedelta(days=31),
            description="Python SQL",
        )
        self.assertEqual(score_job(old_uni, self.profile, now).disposition, "expired")

        old_uni_future_deadline = Job(
            "uit_forum", "uit", "keep-1", "TMA", "TMA Batch 54 Backend Intern",
            location="Ho Chi Minh City", posted_at=now - timedelta(days=35),
            description="Python SQL. Deadline: 2026-12-10",
        )
        r_future = score_job(old_uni_future_deadline, self.profile, now)
        self.assertEqual(r_future.disposition, "matched")
        self.assertEqual(r_future.tier, "tier1")
        self.assertEqual(r_future.deadline_at, "2026-12-10")
        self.assertEqual(r_future.deadline_label, "⏳ Còn 7 ngày (hạn 10/12)")

        old_live_ats = Job(
            "smartrecruiters", "BoschGroup", "keep-2", "Bosch", "Software Engineer Intern",
            location="Ho Chi Minh City", posted_at=now - timedelta(days=190),
            description="Python SQL",
        )
        r_ats = score_job(old_live_ats, self.profile, now)
        self.assertEqual(r_ats.disposition, "matched")
        self.assertEqual(r_ats.tier, "tier1")


if __name__ == "__main__":
    unittest.main()
