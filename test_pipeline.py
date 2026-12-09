"""실제 API 없이 가짜 사람인 응답으로 수집→저장→필터→알림 메시지를 확인. `python -m unittest`"""
import sqlite3
import unittest

import collect
import kakao
from sources import saramin


def fake_job(id, title, loc="서울 &gt; 강남구", code=2, lo=1, hi=5):
    return {"id": id, "url": f"https://www.saramin.co.kr/x?rec_idx={id}",
            "company": {"detail": {"name": "(주)테스트&amp;컴퍼니"}},
            "position": {"title": title, "location": {"name": loc},
                         "experience-level": {"code": code, "min": lo, "max": hi}},
            "keyword": "백엔드", "posting-timestamp": "1765000000", "expiration-timestamp": "1767000000"}


FAKE = {"jobs": {"count": 4, "job": [
    fake_job(1, "Python 백엔드 개발자"),
    fake_job(2, "백엔드 인턴"),                       # 제외 키워드
    fake_job(3, "Python 개발자", loc="부산 &gt; 해운대구"),  # 지역 불일치
    fake_job(4, "Python 시니어", lo=7, hi=0),          # 경력 7년 이상
]}}
FILTER = {"include": ["Python", "백엔드"], "exclude": ["인턴"], "locations": ["서울"], "career_years": 2}


class Pipeline(unittest.TestCase):
    def test_parse(self):
        j = saramin.parse(FAKE)[0]
        self.assertEqual((j["id"], j["company"], j["location"]), ("1", "(주)테스트&컴퍼니", "서울 > 강남구"))
        self.assertEqual((j["exp_min"], j["exp_max"]), (1, 5))
        self.assertEqual(saramin.parse(FAKE)[3]["exp_max"], None)

    def test_filter(self):
        self.assertEqual([collect.matches(j, FILTER) for j in saramin.parse(FAKE)],
                         [True, False, False, False])

    def test_store_dedupes_and_tracks_notified(self):
        db = sqlite3.connect(":memory:")
        db.execute(collect.SCHEMA)
        jobs = saramin.parse(FAKE)
        collect.store(db, jobs, FILTER)
        collect.store(db, jobs, FILTER)  # 같은 공고 다시 들어와도 중복 없음
        self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 4)
        self.assertEqual([j["id"] for j in collect.pending(db)], ["1"])
        db.execute("UPDATE jobs SET notified = 1")
        self.assertEqual(collect.pending(db), [])

    def test_message_fits_kakao_limit(self):
        jobs = [{"company": f"회사{i}", "title": "아주 긴 공고 제목 " * 3} for i in range(30)]
        text = kakao.build_text(jobs)
        self.assertLessEqual(len(text), kakao.TEXT_LIMIT)
        self.assertTrue(text.startswith("새 공고 30건"))
        self.assertIn("외", text)


if __name__ == "__main__":
    unittest.main()
