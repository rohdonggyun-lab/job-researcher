"""실제 API 없이 가짜 사람인 응답으로 수집→저장→필터→알림 메시지를 확인. `python -m unittest`"""
import unittest
import unittest.mock
import xml.etree.ElementTree as ET

import collect
import kakao
from sources import alio, cleaneye, narailter, saramin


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
        # 왜 걸렸는지: 제목과 직무 키워드에서 찾은 포함 키워드
        self.assertEqual(collect.match_hits(saramin.parse(FAKE)[0], FILTER), ["Python", "백엔드"])
        self.assertEqual(collect.match_hits(saramin.parse(FAKE)[0], {}), [])

    def test_store_dedupes_and_tracks_notified(self):
        db = collect.connect(":memory:")
        jobs = saramin.parse(FAKE)
        collect.store(db, jobs, [{"include": ["없는단어"]}, FILTER])  # 조건 중 하나만 맞아도 matched
        collect.store(db, jobs, [FILTER])  # 같은 공고 다시 들어와도 중복 없음
        self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0], 4)
        self.assertEqual([j["id"] for j in collect.pending(db)], ["1"])
        db.execute("INSERT INTO hidden VALUES ('saramin', '1', '')")  # 관심없음은 알림에서 빠짐
        self.assertEqual(collect.pending(db), [])
        db.execute("DELETE FROM hidden")
        db.execute("UPDATE jobs SET notified = 1")
        self.assertEqual(collect.pending(db), [])
        collect.rematch(db, [{"name": "인턴", "include": ["인턴"]}])  # 조건이 바뀌면 matched 재계산
        self.assertEqual([r["id"] for r in db.execute("SELECT id FROM jobs WHERE matched = 1")], ["2"])

    def test_alio_parse_and_filter(self):
        data = {"resultCode": 200, "totalCount": 3, "result": [
            {"recrutPblntSn": 264852, "instNm": "한국전력공사", "recrutPbancTtl": "2026년 신입 데이터 직원 채용",
             "workRgnNmLst": "서울,전남", "ncsCdNmLst": "정보통신", "hireTypeNmLst": "정규직",
             "recrutSeNm": "신입", "srcUrl": "", "pbancBgngYmd": "20261201", "pbancEndYmd": "20261215"},
            {"recrutPblntSn": 1, "instNm": "기관", "recrutPbancTtl": "데이터 체험형", "workRgnNmLst": "서울",
             "hireTypeNmLst": "청년인턴(체험형)", "recrutSeNm": "신입+경력"},
            {"recrutPblntSn": 2, "instNm": "기관", "recrutPbancTtl": "데이터 경력직", "workRgnNmLst": "서울",
             "recrutSeNm": "경력"},
        ]}
        jobs = alio.parse(data)
        self.assertEqual(jobs[0]["url"], "https://job.alio.go.kr/recruitview.do?idx=264852")
        self.assertEqual((jobs[0]["posted_at"], jobs[0]["deadline"]), ("2026-12-01", "2026-12-15"))
        self.assertEqual([(j["exp_min"], j["exp_max"]) for j in jobs], [(0, 0), (None, None), (1, None)])
        f = {"include": ["데이터"], "exclude": ["인턴"], "locations": ["서울"], "career_years": 0}
        self.assertEqual([collect.matches(j, f) for j in jobs], [True, False, False])
        self.assertTrue(collect.matches(jobs[0], {**f, "career_years": 3}))  # 신입 공고는 경력자도 통과
        watch = {"include": [], "companies": [jobs[2]["company"][:4]]}  # 관심 기관: 키워드·경력 무관
        self.assertEqual([collect.matches(j, watch) for j in jobs], [j["company"] == jobs[2]["company"] for j in jobs])

    def test_narailter_parse(self):
        root = ET.fromstring(
            "<response><header><resultCode>00</resultCode></header><body><items>"
            "<item><areacode>44150</areacode><enddate>20261220</enddate><idx>401638</idx>"
            "<insttname>공주교육대학교</insttname><regdate>20261209</regdate>"
            "<title>전산8급 전입 희망자 모집 공고</title><type01>e01</type01><type02>g01</type02></item>"
            "<item><areacode>00000</areacode><idx>2</idx><title>행정 채용</title></item>"
            "<item><areacode>52000,52000</areacode><idx>3</idx><title>최종합격자 공고</title></item>"
            "</items></body></response>")
        jobs = narailter.parse(root)
        self.assertEqual(len(jobs), 2)  # 합격자 공고 제외
        j = jobs[0]
        self.assertEqual((j["location"], j["keywords"]), ("충남", "공개경쟁채용 국가공무원"))
        self.assertEqual((j["posted_at"], j["deadline"]), ("2026-12-09", "2026-12-20"))
        self.assertEqual(j["url"], "https://www.gojobs.go.kr/apmView.do?empmnsn=401638")
        self.assertTrue(collect.matches(jobs[1], {"locations": ["서울"]}))  # 전국 공고는 지역 무관 통과

    def test_attachment_matching(self):
        job = {"title": "직원 공개채용", "keywords": "", "location": "서울", "exp_min": None, "exp_max": None,
               "attach_text": "=== 공고.pdf ===\n담당업무: 유튜브 채널 운영, 홍보영상 제작. 서류는 pdf 로 제출"}
        f = {"include": ["유튜브", "홍보영상", "PD"], "exclude": ["전입"]}
        self.assertEqual(collect.match_hits(job, f), ["유튜브 (첨부)", "홍보영상 (첨부)"])  # 'PD' 는 'pdf' 에 안 걸림
        self.assertIsNone(collect.match_hits(job, {"include": ["유튜브", "숏폼"]}))  # 키워드 하나뿐이면 잡음으로 봄
        self.assertIsNotNone(collect.match_hits({**job, "attach_text": job["attach_text"] + " 전입"}, f))  # 제외는 제목만
        # 흔한 키워드(상투어)끼리만 걸리면 첨부 매칭 아님, 하나라도 드문 키워드가 있으면 매칭
        self.assertIsNone(collect.match_hits(job, f, common={"유튜브", "홍보영상"}))
        self.assertIsNotNone(collect.match_hits(job, f, common={"유튜브"}))
        db = collect.connect(":memory:")
        db.executemany("INSERT INTO details (source, id, text) VALUES ('x', ?, ?)",
                       [(str(i), "전산 시스템" if i < 3 else "기타") for i in range(10)])
        self.assertEqual(collect.refresh_common(db, [{"include": ["전산", "유튜브"]}]), {"전산"})
        self.assertEqual(collect.common_keywords(db), {"전산"})

    def test_cleaneye(self):
        import attach
        item = lambda no, org, title, end: (
            f"<item><NO>{no}</NO><ENT_NAME>{org}</ENT_NAME><ENT_TITLE>{title}</ENT_TITLE><SIDO_CD>경상남도</SIDO_CD>"
            f"<EMPLOY_GB>신입</EMPLOY_GB><JOB_TYPE>기간제</JOB_TYPE><ENT_RECRUIT>-</ENT_RECRUIT>"
            f"<PUB_DATE>2026-12-14</PUB_DATE><PUB_END_DATE>{end}</PUB_END_DATE></item>")
        xml = lambda msg, items="": ET.fromstring(f"<response><h><resultMsg>{msg}</resultMsg></h><b>{items}</b></response>")
        jobs = cleaneye.parse(xml("SUCCESS_INFO",
            item(1, "(재)가나문화재단", "2026년 4차 가나문화재단 기간제 직원 채용 공고", "2099-12-24")
            + item(2, "가나문화재단", "2026년 5차 기간제 직원 채용 공고", "2099-12-24")
            + item(3, "가나문화재단", "최종합격자 공고", "2099-12-24")))
        self.assertEqual([j["id"] for j in jobs], ["1", "2"])  # 합격자 공고는 뺌
        self.assertEqual((jobs[0]["location"], jobs[0]["keywords"], jobs[0]["exp_max"], jobs[0]["deadline"]),
                         ("경남", "기간제", 0, "2099-12-24"))
        self.assertEqual(cleaneye.parse(xml("NONOTEXISTDATA_ERROR")), [])
        with self.assertRaises(RuntimeError):
            cleaneye.parse(xml("DATABASE_ERROR"))
        # 나라일터에 먼저 올라온 같은 공고(1)는 넣지 않고, 차수가 다른 공고(2)는 넣음
        db = collect.connect(":memory:")
        other = {**jobs[0], "source": "narailter", "id": "9", "company": "재단법인 가나문화재단",
                 "title": "&lt;2026년 4차&gt; 가나문화재단 기간제 직원(비서) 채용 공고"}
        collect.store(db, [other], [FILTER])
        collect.store(db, jobs, [FILTER])
        self.assertEqual([r[0] for r in db.execute("SELECT id FROM jobs ORDER BY id")], ["2", "9"])
        page = "<a href=\"javascript:fn_FileDown('up.pdf','공고 &amp; 안내.pdf','a|b|','채용정보');\">" \
               "<a href=\"javascript:fn_FileDown('f.hwp','입사지원서.hwp','a|b|','채용정보');\">"
        [(name, req)] = attach._links(jobs[0], page)
        self.assertEqual(name, "공고 & 안내.pdf")
        self.assertIn(b"UPLOAD_FILENAME=up.pdf", req.data)

    def test_rate_limited(self):
        import urllib.error
        import attach
        db = collect.connect(":memory:")
        for src, i in (("cleaneye", "1"), ("cleaneye", "2"), ("alio", "3")):
            db.execute("INSERT INTO jobs (source, id, company, title, first_seen) VALUES (?, ?, '기관', '공고', ?)", (src, i, i))
        calls = []
        def download(job):
            calls.append(job["source"])
            if job["source"] == "cleaneye":
                raise urllib.error.HTTPError("u", 429, "", {}, None)
            return []
        with unittest.mock.patch.object(attach, "download", download):
            collect.fetch_attachments(db, [])
        self.assertEqual(sorted(calls), ["alio", "cleaneye"])  # 막히면 그 출처는 바로 멈춤
        self.assertEqual([r[0] for r in db.execute("SELECT id FROM details")], ["3"])  # 다음 실행 때 다시 받게 남김
        db.execute("UPDATE jobs SET matched = 1")
        db.execute("UPDATE details SET text = NULL")
        self.assertEqual([j["id"] for j in collect.pending(db)], ["3"])  # 공고문을 못 받은 클린아이 공고는 카톡 보류

    def test_requirements(self):
        import json
        import summary
        ok = {"kind": "기술", "name": " Premiere Pro ", "level": "우대", "have": True}
        base = {"summary": "s", "relevant": True, "eligibility": "가능", "field": "영상 제작", "duties": "편집",
                "requirements": [ok, {**ok, "name": "Nuke", "have": "?"}, {**ok, "kind": "기타"}, {**ok, "name": ""}, "x"]}
        res = summary.parse(json.dumps(base))
        self.assertEqual([(r["name"], r["have"]) for r in res["requirements"]], [("Premiere Pro", True), ("Nuke", None)])
        self.assertEqual(summary.parse(json.dumps({**base, "relevant": False}))["requirements"], [])
        db = collect.connect(":memory:")
        collect.ensure_profile(db)
        for i in "12":
            db.execute("INSERT INTO jobs (source, id, company, title) VALUES ('alio', ?, '기관', '공고')", (i,))
            collect._save_assessment(db, {"source": "alio", "id": i, "company": "기관"}, res, [])
        self.assertEqual(collect.skill_names(db), ["Nuke", "Premiere Pro"])
        n = lambda: db.execute("SELECT COUNT(*) FROM assessments").fetchone()[0]
        collect.answer(db, "출생 연도는?", "1990")  # 처음 답한 것: 이 정보를 묻지 않은 공고는 그대로
        self.assertEqual(n(), 2)
        collect.answer(db, "출생 연도는?", "1991")  # 답이 바뀌면 모두 다시 판단하되, 그때까지 이전 판단은 남김
        self.assertEqual(n(), 2)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM assessments WHERE assessed_at IS NULL").fetchone()[0], 2)

    def test_documents(self):
        import gc, json, os, tempfile
        from fastapi.testclient import TestClient
        import server, summary
        line = lambda facts: json.dumps({"type": "result", "result": json.dumps({"facts": facts}) + "\n군말"})
        self.assertEqual(summary.parse_facts("{}\n" + line(["자격증: 가", "번호 900101-1234567", 3])),
                         "자격증: 가\n번호 (번호 삭제)")
        with self.assertRaises(RuntimeError):
            summary.parse_facts("오류")
        with self.assertRaises(ValueError):
            summary.read_document("a.docx", b"PK")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.db")
            real = collect.connect
            connect = lambda *_: real(path)
            with unittest.mock.patch.object(collect, "connect", connect), \
                 unittest.mock.patch.object(summary, "read_document", lambda n, d: "자격증: 정보처리기사"):
                c = TestClient(server.app)
                up = lambda name, data: c.post("/api/documents", content=data, headers={"X-File-Name": name})
                i = up("%EC%9E%90%EA%B2%A9.pdf", b"%PDF raw").json()["id"]
                self.assertEqual(up("a.pdf", b"").status_code, 400)
                with unittest.mock.patch.object(server, "MAX_DOC", 3):
                    self.assertEqual(up("a.pdf", b"1234").status_code, 413)
                r = c.get(f"/api/documents/{i}/file")
                self.assertEqual((r.content, r.headers["content-type"]), (b"%PDF raw", "application/pdf"))  # 원본 그대로
                h = up("x.html", b"<script>").json()["id"]
                self.assertIn("attachment", c.get(f"/api/documents/{h}/file").headers["content-disposition"])
                c.post(f"/api/documents/{i}/read")
                self.assertEqual(collect.profile(connect()), [])  # 확인 전에는 판단에 쓰지 않음
                c.put(f"/api/documents/{i}", json={"note": "자격증: 정보처리기사"})
                self.assertEqual(collect.profile(connect()), [("서류로 확인된 내용:", "자격증: 정보처리기사")])
                self.assertEqual([d["name"] for d in c.get("/api/documents").json()], ["x.html", "자격.pdf"])
                c.delete(f"/api/documents/{i}")
                self.assertEqual(collect.profile(connect()), [])
            gc.collect()  # 남은 DB 연결을 닫아야 윈도우에서 임시 폴더가 지워짐

    def test_tracks(self):
        import json
        import summary
        t = lambda name, e: {"name": name, "eligibility": e, "reason": f"{name} 이유"}
        base = {"summary": "s", "relevant": True, "eligibility": "미달", "reason": "x", "questions": ["q?"], "fit": 4,
                "deadline": "2099-01-06", "tracks": [t("개발", "미달"), t("홍보", "확인 필요"), t("무효", "아마도"), "x"]}
        res = summary.parse(json.dumps(base))
        self.assertEqual([x["name"] for x in res["tracks"]], ["개발", "홍보"])
        # 전체 판단은 분야별 판단 중 가장 좋은 것을 따름
        self.assertEqual((res["eligibility"], res["reason"], res["questions"]), ("확인 필요", "홍보 이유", ["q?"]))
        self.assertEqual((res["fit"], res["deadline"]), (4, "2099-01-06"))
        bad = summary.parse(json.dumps({**base, "fit": 9, "deadline": "채용 시까지", "relevant": False}))
        self.assertEqual((bad["fit"], bad["deadline"], bad["tracks"]), (None, None, []))

    def test_screen_titles(self):
        import summary
        db = collect.connect(":memory:")
        for i, title in enumerate(["AI경력직 채용", "AI경력직 인턴", "조리사 채용"]):
            db.execute("INSERT INTO jobs (source, id, company, title, matched, first_seen) VALUES ('alio', ?, '기관', ?, 0, ?)", (str(i), title, 9 - i))
        f = [{"name": "개발", "include": ["백엔드"], "exclude": ["인턴"]}]
        with unittest.mock.patch.object(summary, "_claude", side_effect=RuntimeError("한도")):
            self.assertEqual(collect.screen_titles(db, f), 0)  # 실패하면 다음 실행 때 다시
        with unittest.mock.patch.object(summary, "_claude", return_value='{"picked": {"0": "개발", "1": "개발", "2": "없는 분야", "99": "개발"}}') as m:
            self.assertEqual(collect.screen_titles(db, f), 1)
            self.assertEqual(collect.screen_titles(db, f), 0)  # 본 제목은 다시 묻지 않음
        self.assertEqual(m.call_count, 1)
        matched = lambda: [r[0] for r in db.execute("SELECT id FROM jobs WHERE matched = 1")]
        self.assertEqual(matched(), ["0"])  # 제외 키워드는 그대로 적용
        collect.rematch(db, f)
        self.assertEqual(matched(), ["0"])  # 조건을 저장해도 유지
        collect.rematch(db, [{**f[0], "name": "IT"}])  # 관심 분야가 바뀌면 다시 볼 대상
        self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs WHERE screened IS NULL").fetchone()[0], 3)

    def test_assess_time_limit(self):
        import json, summary, threading, time
        db = collect.connect(":memory:")
        for i in "12":
            db.execute("INSERT INTO jobs (source, id, company, title, matched) VALUES ('alio', ?, '기관', '공고', 1)", (i,))
            db.execute("INSERT INTO details (source, id, text) VALUES ('alio', ?, '본문')", (i,))
        res = summary.parse(json.dumps({"summary": "s", "relevant": True, "eligibility": "가능"}))
        stuck = threading.Event()
        def assess(job, *a):
            if job["id"] == "1":
                stuck.wait(5)
            return res
        with unittest.mock.patch.object(collect.attach, "page_text", return_value=""), \
             unittest.mock.patch.object(summary, "assess", assess):
            t = time.monotonic()
            with unittest.mock.patch.object(collect, "ASSESS_WAIT_UNTIL", 1):
                self.assertEqual(collect.assess_jobs(db, []), 1)  # 하나가 멈춰도 나온 것은 저장하고
            self.assertLess(time.monotonic() - t, 4)  # 카톡 단계로 넘어감
            stuck.set()
            self.assertEqual(collect.assess_jobs(db, [], started=t - 9999), 0)  # 시간이 지났으면 새로 시작하지 않음
            self.assertEqual(collect.assess_jobs(db, []), 1)  # 다음 실행 때 이어서

    def test_notice_images(self):
        import attach, summary
        text = "=== 공고문.jpg ===\n\n\n=== 입사지원서.pdf ===\n\n\n=== 안내.pdf ===\n글자 있음\n\n=== 양식.hwp ===\n"
        self.assertEqual(attach.unread(text), ["공고문.jpg"])
        self.assertEqual(attach.unread(None), [])
        job = {"source": "alio", "id": "1", "text": text}
        with unittest.mock.patch.object(attach, "download", return_value=[("공고문.jpg", b"x")]), \
             unittest.mock.patch.object(summary, "read_notice", return_value="AI 개발자 모집"):
            got = collect._read_notices(job)
        self.assertIn("=== 공고문.jpg ===\nAI 개발자 모집", got)
        self.assertEqual(attach.unread(got), [])  # 한 번 읽으면 다시 받지 않음
        with unittest.mock.patch.object(attach, "download", side_effect=OSError("끊김")):
            self.assertEqual(collect._read_notices(job), text)
        import io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (1000, 6000)).save(buf, "PNG")
        self.assertEqual(len(summary._image(buf.getvalue())), 5)  # 긴 공고 이미지는 잘라서 보냄

    def test_manual_and_prep(self):
        import base64, gc, json, os, tempfile
        from fastapi.testclient import TestClient
        import server, summary
        answer = {"summary": "분야: PD 1명", "relevant": False, "eligibility": "가능", "reason": "", "field": "영상", "fit": 5,
                  "tracks": [{"name": "PD", "eligibility": "가능", "reason": "경력 충족"}],
                  "company": "숏폼회사", "title": "PD 채용", "location": "서울", "deadline": "2099-01-01"}
        f = [{"name": "영상", "include": ["영상"], "exclude": ["PD"], "locations": ["부산"]}]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "t.db")
            real = collect.connect
            connect = lambda *_: real(path)
            with unittest.mock.patch.object(collect, "connect", connect), \
                 unittest.mock.patch.object(collect, "load_config", lambda: {"filter": f}), \
                 unittest.mock.patch.object(summary, "read_notice", lambda n, d: "캡처 글자"), \
                 unittest.mock.patch.object(summary, "_claude", return_value=json.dumps(answer)) as claude:
                c = TestClient(server.app)
                text = "숏폼 PD를 모집합니다. 자격: 영상 제작 경력 1년 이상, 마감 1월 1일"
                self.assertEqual(c.post("/api/manual", json={"text": text, "url": "javascript:alert(1)"}).status_code, 400)
                self.assertEqual(c.post("/api/manual", json={"text": "짧음"}).status_code, 400)
                claude.return_value = "모르겠어요"
                self.assertEqual(c.post("/api/manual", json={"text": text}).status_code, 502)
                self.assertEqual(c.get("/api/jobs").json(), [])  # 판단에 실패하면 남기지 않음
                claude.return_value = json.dumps(answer)
                r = c.post("/api/manual", json={"text": text, "files": [{"name": "a.png", "data": base64.b64encode(b"x").decode()}]})
                [job] = c.get("/api/jobs").json()
                self.assertEqual((job["id"], job["company"], job["deadline"]), (r.json()["id"], "숏폼회사", "2099-01-01"))
                # 내가 고른 공고라 제외 키워드·지역 조건과 관계없이 조건에 맞는 공고로 남고, 카톡은 안 보냄
                collect.rematch(connect(), f)
                self.assertEqual(c.get("/api/jobs").json()[0]["profiles"], [{"name": "영상", "hits": ["직접 추가"]}])
                self.assertEqual(collect.pending(connect()), [])
                self.assertIn("캡처 글자", c.get(f"/api/jobs/manual/{job['id']}/text").text)

                db = connect()
                db.execute("INSERT INTO documents (id, name, note, confirmed) VALUES (7, '홍길동_자격증.pdf', '자격증: 가', 1)")
                db.commit()
                url = f"/api/jobs/manual/{job['id']}/prep"
                claude.return_value = json.dumps({"documents": [{"name": "자격증 사본", "kind": "발급", "doc": 1},
                                                                {"name": "이력서", "kind": "작성", "doc": 5}, "x"]})
                docs = c.post(url + "/checklist", json={"track": "PD"}).json()["documents"]
                self.assertEqual([(d["name"], d["doc"]) for d in docs], [("자격증 사본", 7), ("이력서", None)])
                self.assertNotIn("홍길동", claude.call_args.args[1])  # 파일 이름은 보내지 않음
                c.put(url, json={"documents": [{**docs[0], "done": True}, docs[1]], "draft": ""})
                self.assertEqual([d["done"] for d in c.post(url + "/checklist", json={}).json()["documents"]], [True, False])
                c.put("/api/experience", json={"text": "숏폼 30편 제작"})
                self.assertFalse(any("숏폼 30편" in a for _, a in collect.profile(connect())))  # 자격 판단에는 쓰지 않음
                claude.return_value = "군말 <초안>\n지원 동기\n</초안> 군말"
                self.assertEqual(c.post(url + "/draft", json={"track": "PD"}).json()["draft"], "지원 동기")
                self.assertIn("숏폼 30편 제작", claude.call_args.args[1])
                self.assertEqual(c.get(url).json()["draft"], "지원 동기")
                self.assertEqual(c.get("/api/jobs/alio/none/prep").json()["documents"], [])
                self.assertEqual(c.post("/api/jobs/alio/none/prep/draft", json={}).status_code, 404)
                # 공고문의 접수 마감일이 출처의 마감일보다 이르면 그 날을 보여줌
                db.execute("UPDATE assessments SET closes = '2098-12-01'")
                db.commit()
                self.assertEqual(c.get("/api/jobs").json()[0]["deadline"], "2098-12-01")
                db.close()
            gc.collect()

    def test_attachment_text(self):
        import io, struct, zipfile
        import attach
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Contents/section0.xml", '<hp:p id="1"><hp:run><hp:t>홍보 &amp; 영상</hp:t></hp:run></hp:p>')
        self.assertEqual(attach.extract("a.hwpx", buf.getvalue()), "홍보 & 영상")
        # HWP 문단: 표 같은 8글자 제어문자는 건너뛰고, 서로게이트 쌍(𠀀)은 한 글자로
        para = "가".encode("utf-16-le") + struct.pack("<H", 11) + b"\0" * 14 + "𠀀나".encode("utf-16-le")
        self.assertEqual(attach._para(para), "가𠀀나")
        self.assertEqual(attach.extract("x.zip", b"PK"), "")

    def test_job_message(self):
        import json, summary
        j = {"company": "기관", "title": "직원 채용", "url": "https://x", "hits": ["유튜브 (첨부)", "홍보 (첨부)"],
             "attach_text": "주요 업무는 유튜브 채널 운영입니다", "summary": "분야: 홍보 1명\n자격: " + "긴 줄" * 40}
        table = lambda m: {i["item"]: i["item_op"] for i in m["item_content"]["items"]}
        m = kakao.build_job(j)
        self.assertIn("[첨부에서 발견]", m["content"]["description"])
        self.assertEqual(table(m)["분야"], "홍보 1명")
        self.assertEqual(len(table(m)["자격"]), 25)  # 칸을 넘치면 자름
        res = summary.parse(json.dumps({"summary": "s", "relevant": True, "eligibility": "가능", "brief": {"급여": " 연 4천 ", "기타": "x", "일정": 3}}))
        m = kakao.build_job({**j, "eligibility": "가능", "reason": "경력 충족", "brief": res["brief"]})
        self.assertEqual((table(m), m["item_content"]["sum_op"], m["content"]["description"]), ({"급여": "연 4천"}, "✅ 지원 가능", "경력 충족"))
        out = {"summary": "s", "relevant": True, "eligibility": "가능", "reason": "영상 분야", "chance": "낮음", "chance_reason": "NCS 필기 부담"}
        chance = lambda **k: {x: summary.parse(json.dumps({**out, **k}))[x] for x in ("eligibility", "reason", "chance", "chance_reason")}
        end = lambda m: (m["item_content"]["sum"], m["item_content"]["sum_op"])
        m = kakao.build_job({**j, **chance()})
        self.assertEqual((end(m), m["content"]["description"]), (("가능성", "🔴 낮음"), "✅ 지원 가능 · NCS 필기 부담"))
        self.assertEqual(end(kakao.build_job({**j, **chance(eligibility="확인 필요")})), ("가능성", "🔴 낮음·확인 필요"))
        self.assertEqual(end(kakao.build_job({**j, **chance(eligibility="미달")})), ("판단", "⛔ 자격 미달"))  # 미달이면 가능성을 따지지 않음
        self.assertIsNone(chance(chance="아주 높음")["chance"])
        self.assertEqual(kakao.build_list([{**j, **chance()}])["item_content"]["items"][0]["item"], "가능성 낮음")
        self.assertEqual(table(kakao.build_job({**j, "summary": None, "deadline": "2099-01-01"}))["마감"], "2099-01-01")

    def test_assessment(self):
        import summary
        from unittest import mock
        out = '설명 {"summary": "분야: 홍보 1명", "relevant": true, "eligibility": "확인 필요", "reason": "병역 요건", "questions": ["병역 사항은?"]} 끝'
        self.assertEqual(summary.parse(out)["questions"], ["병역 사항은?"])
        self.assertEqual(summary.parse(out.replace("확인 필요", "가능"))["questions"], [])  # 가능이면 질문 없음
        self.assertIsNone(summary.parse('{"summary": "x", "relevant": true, "eligibility": "아마도"}'))
        self.assertIsNone(summary.parse(out.replace('"relevant": true, ', '')))  # 관련 여부 빠지면 실패
        self.assertIsNone(summary.parse("JSON 아님"))

        db = collect.connect(":memory:")
        collect.store(db, saramin.parse(FAKE), [FILTER])
        db.execute("UPDATE jobs SET source = 'alio', deadline = NULL")  # 가짜 공고 마감일은 이미 지남
        db.execute("INSERT INTO details (source, id, text) VALUES ('alio', '1', '첨부 본문')")
        ids = lambda: [j["id"] for j in collect.pending(db)]
        self.assertNotIn("1", ids())  # 공고문이 있는데 판단 전이면 알림 보류
        res = summary.parse(out)
        with mock.patch.object(collect.attach, "page_text", return_value="페이지"), \
             mock.patch.object(collect.summary, "assess", return_value=res) as m:
            self.assertEqual(collect.assess_jobs(db, [{**FILTER, "name": "개발"}]), 1)
            self.assertEqual(collect.assess_jobs(db, [{**FILTER, "name": "개발"}]), 0)  # 이미 판단한 공고는 다시 안 함
        self.assertIn("첨부 본문", m.call_args.args[1])
        self.assertIn("1", ids())
        db.execute("UPDATE assessments SET relevant = 0")  # 관심 분야 직무가 아니면 알림 안 함
        self.assertNotIn("1", ids())
        q = "병역 사항은?"  # Claude 가 낸 새 질문은 시드 질문과 문장이 다르면 따로 추가됨
        self.assertEqual(db.execute("SELECT COUNT(*) FROM profile WHERE question LIKE '병역%'").fetchone()[0], 2)
        jobs = [{"source": "alio", "id": "1"}]
        collect.add_assessment(db, jobs)
        self.assertEqual((jobs[0]["eligibility"], jobs[0]["summary"]), ("확인 필요", "분야: 홍보 1명"))
        self.assertEqual(kakao.build_job({**jobs[0], "company": "기관", "title": "제목", "url": ""})["item_content"]["sum_op"], "❓ 확인 필요")
        collect.answer(db, q, "군필")  # 답하면 그 질문을 물은 공고는 다시 판단 대상
        self.assertEqual(db.execute("SELECT COUNT(*) FROM assessments").fetchone()[0], 0)
        self.assertIn((q, "군필"), collect.profile(db))

    def test_message_fits_kakao_limit(self):
        jobs = [{"company": f"회사{i}", "title": "아주 긴 공고 제목 " * 3, "url": "https://x"} for i in range(30)]
        m = kakao.build_list(jobs)
        self.assertEqual(m["content"]["title"], "새 공고 30건 더")
        self.assertEqual(len(m["item_content"]["items"]), 5)
        self.assertTrue(all(len(i["item"]) <= 6 and len(i["item_op"]) <= 25 for i in m["item_content"]["items"]))
        self.assertEqual(m["item_content"]["sum_op"], "25건 더 있음")


if __name__ == "__main__":
    unittest.main()
