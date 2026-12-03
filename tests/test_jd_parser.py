try:
    import _support  # noqa: F401
except ImportError:
    from tests import _support  # noqa: F401

import unittest
from datetime import date

from job_radar.jd_parser import (
    deadline_label,
    detect_fresh_grad_welcome,
    experience_label,
    extract_deadline,
    extract_experience,
    extract_flags,
    html_to_text,
)


class HtmlToTextTests(unittest.TestCase):
    def test_strips_scripts_preserves_block_newlines_and_unescapes(self):
        fragment = """
        <style>.x { color: red; }</style>
        <script>alert("ignore 5 years");</script>
        <div><h2>Requirements</h2><ul><li>1-2 years &amp; SQL</li><li>Freshers welcome<br>Ho Chi Minh</li></ul></div>
        """
        text = html_to_text(fragment)
        self.assertNotIn("alert", text)
        self.assertNotIn("color: red", text)
        self.assertEqual(
            text.splitlines(),
            ["Requirements", "1-2 years & SQL", "Freshers welcome", "Ho Chi Minh"],
        )


class ExtractExperienceTests(unittest.TestCase):
    def test_english_patterns_and_number_words(self):
        cases = [
            ("At least three (3) years of experience in Java", 3.0, False, False),
            ("Minimum of 2 years of experience in backend", 2.0, False, False),
            ("3-5 yrs of experience with Spring Boot", 3.0, False, False),
            ("5 YOE in distributed systems", 5.0, False, False),
            ("0-3 years of experience in software development", 0.0, False, False),
            ("2-3 years of experience building APIs", 2.0, False, False),
            ("3+ years required", 3.0, False, False),
            ("More than 2 years of experience", 2.0, True, False),
            ("6 months of experience with Python", 0.5, False, False),
            ("Under 3 years of experience", 0.0, False, False),
            ("Less than 2 years of experience", 0.0, False, False),
        ]
        for text, min_years, strict, optional in cases:
            with self.subTest(text=text):
                info = extract_experience(text)
                self.assertIsNotNone(info)
                self.assertEqual(info["min_years"], min_years)
                self.assertEqual(info["strict"], strict)
                self.assertEqual(info["optional"], optional)
                self.assertTrue(info["snippet"])

    def test_vietnamese_patterns_and_number_words(self):
        cases = [
            ("Tối thiểu 3 năm kinh nghiệm lập trình", 3.0, False, False),
            ("Ít nhất ba năm kinh nghiệm Java", 3.0, False, False),
            ("Trên 2 năm kinh nghiệm làm việc", 2.0, True, False),
            ("1-3 năm kinh nghiệm phát triển web", 1.0, False, False),
            ("Kinh nghiệm: dưới 3 năm", 0.0, False, False),
            ("Từ 1 đến dưới 3 năm kinh nghiệm", 1.0, False, False),
            ("6 tháng kinh nghiệm thực tế", 0.5, False, False),
        ]
        for text, min_years, strict, optional in cases:
            with self.subTest(text=text):
                info = extract_experience(text)
                self.assertIsNotNone(info)
                self.assertEqual(info["min_years"], min_years)
                self.assertEqual(info["strict"], strict)
                self.assertEqual(info["optional"], optional)

    def test_optional_vs_required_precedence(self):
        opt = extract_experience("3 years preferred; fresh graduates welcome")
        self.assertIsNotNone(opt)
        self.assertEqual(opt["min_years"], 3.0)
        self.assertTrue(opt["optional"])

        opt_vi = extract_experience("Ưu tiên ứng viên có 2 năm kinh nghiệm")
        self.assertIsNotNone(opt_vi)
        self.assertTrue(opt_vi["optional"])

        mixed = extract_experience(
            "Requirements:\n- 1 year experience in Python\nNice to have:\n- 4 years experience in Go"
        )
        self.assertIsNotNone(mixed)
        self.assertEqual(mixed["min_years"], 1.0)
        self.assertFalse(mixed["optional"])

    def test_ignores_non_requirement_numbers(self):
        noise = (
            "Candidate 22 years old. 15 ngày phép/năm. "
            "Company founded 10 years ago. Công ty thành lập hơn 8 năm."
        )
        self.assertIsNone(extract_experience(noise))
        self.assertIsNone(extract_experience(""))


class FlagsLabelAndFreshGradTests(unittest.TestCase):
    def test_extract_flags_and_talent_program(self):
        self.assertEqual(
            extract_flags("Paid internship with opportunity to convert to full-time in MoMo Talent Program"),
            ["convert", "paid", "talent_program"],
        )
        self.assertEqual(
            extract_flags("Thực tập có lương, cơ hội chuyển lên nhân viên chính thức"),
            ["convert", "paid"],
        )
        self.assertEqual(extract_flags("Chương trình tài năng trẻ 2026"), ["talent_program"])
        self.assertEqual(extract_flags("Talent Acquisition Partner"), [])
        self.assertEqual(extract_flags(""), [])

    def test_experience_label_formats(self):
        self.assertEqual(experience_label(None), "Không ghi số năm")
        self.assertEqual(experience_label({"read": False}), "Chưa đọc được JD")
        self.assertEqual(experience_label({"min_years": 0.0, "strict": False, "optional": False}), "0 năm (nhận fresher)")
        self.assertEqual(experience_label({"min_years": 2.0, "strict": False, "optional": False}), "≥ 2 năm")
        self.assertEqual(experience_label({"min_years": 2.0, "strict": True, "optional": False}), "> 2 năm")
        self.assertEqual(experience_label({"min_years": 0.5, "strict": False, "optional": False}), "≥ 6 tháng")
        self.assertEqual(experience_label({"min_years": 3.0, "strict": False, "optional": True}), "≥ 3 năm (ưu tiên)")

    def test_detect_fresh_grad_welcome(self):
        positive_texts = [
            ("Software Engineer", "Fresh graduates welcome"),
            ("Backend Developer", "New grad role"),
            ("Java Developer", "Fresher welcome to apply"),
            ("Lập trình viên", "Chấp nhận sinh viên mới ra trường"),
            ("Lập trình viên", "Không yêu cầu kinh nghiệm"),
            ("Kỹ sư phần mềm", "Ứng viên mới tốt nghiệp"),
            ("Software Intern", "Join our engineering team"),
            ("Engineering Trainee", "6-month program"),
        ]
        for title, body in positive_texts:
            with self.subTest(title=title, body=body):
                self.assertTrue(detect_fresh_grad_welcome(title, body))

        self.assertTrue(detect_fresh_grad_welcome("Engineer", "", {"is_momo_talent": True}))
        self.assertFalse(detect_fresh_grad_welcome("International Business Analyst", "Internal systems only"))
        self.assertFalse(detect_fresh_grad_welcome("Backend Engineer", "3+ years required"))


class DeadlineTests(unittest.TestCase):
    def test_extract_deadline_en_vi_formats_and_year_inference(self):
        ref = date(2026, 12, 3)
        cases = [
            ("Hạn nộp hồ sơ: 25/12/2026", date(2026, 12, 25)),
            ("Hạn ứng tuyển: 25-12-2026", date(2026, 12, 25)),
            ("Hạn chót: 25.12.2026", date(2026, 12, 25)),
            ("Deadline: 2026-12-25", date(2026, 12, 25)),
            ("Closing date: Dec 25, 2026", date(2026, 12, 25)),
            ("Apply by 25 Dec 2026", date(2026, 12, 25)),
            ("Application closes December 25, 2026", date(2026, 12, 25)),
            ("Hạn đăng ký: đến hết ngày 18/12", date(2026, 12, 18)),
            ("Registration closes before 15/01", date(2027, 1, 15)),
            ("Apply before 30/11", date(2026, 11, 30)),
            ("Hết hạn trước ngày 20/12", date(2026, 12, 20)),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(extract_deadline(text, reference_date=ref), expected)

    def test_extract_deadline_ignores_invalid_dates_and_missing_cues(self):
        ref = date(2026, 12, 3)
        self.assertIsNone(extract_deadline("Hạn nộp: 31/02/2026", reference_date=ref))
        self.assertIsNone(extract_deadline("Published on 25/12/2026 without cue", reference_date=ref))
        self.assertIsNone(extract_deadline("Deadline is flexible; check back next month: 25/12/2026", reference_date=ref))
        self.assertIsNone(extract_deadline("", reference_date=ref))

    def test_deadline_label_countdown_and_expired(self):
        today = date(2026, 12, 3)
        self.assertEqual(deadline_label(None, today), "")
        self.assertEqual(deadline_label(date(2026, 12, 1), today), "ĐÃ HẾT HẠN (01/12)")
        self.assertEqual(deadline_label(date(2026, 12, 3), today), "⏳ Hạn chót hôm nay (03/12)")
        self.assertEqual(deadline_label(date(2026, 12, 8), today), "⏳ Còn 5 ngày (hạn 08/12)")


if __name__ == "__main__":
    unittest.main()
