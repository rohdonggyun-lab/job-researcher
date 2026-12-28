"""공고 수집 → 저장 → 조건 필터 → 새 공고 카톡 알림. 작업 스케줄러로 주기 실행."""
import html
import json
import os
import re
import sqlite3
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, TimeoutError, as_completed
from datetime import datetime, timezone
from pathlib import Path

import attach
import kakao
import summary
from sources import alio, cleaneye, narailter, saramin

ROOT = Path(__file__).parent
CONFIG = ROOT / "config.json"
DB = ROOT / "jobs.db"
SOURCES = [saramin, alio, narailter, cleaneye]

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    source TEXT, id TEXT, company TEXT, title TEXT, location TEXT, keywords TEXT,
    exp_min INTEGER, exp_max INTEGER, url TEXT, posted_at TEXT, deadline TEXT,
    first_seen TEXT, matched INTEGER, notified INTEGER DEFAULT 0,
    PRIMARY KEY (source, id)
);
CREATE TABLE IF NOT EXISTS applications (
    source TEXT, id TEXT, status TEXT, memo TEXT, updated_at TEXT,
    PRIMARY KEY (source, id)
);
CREATE TABLE IF NOT EXISTS hidden (
    source TEXT, id TEXT, hidden_at TEXT,
    PRIMARY KEY (source, id)
);
CREATE TABLE IF NOT EXISTS details (
    source TEXT, id TEXT, fetched_at TEXT, text TEXT, summary TEXT,
    PRIMARY KEY (source, id)
);
CREATE TABLE IF NOT EXISTS attachments (
    source TEXT, id TEXT, name TEXT, path TEXT,
    PRIMARY KEY (source, id, name)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS assessments (
    source TEXT, id TEXT, eligibility TEXT, reason TEXT, questions TEXT, assessed_at TEXT,
    PRIMARY KEY (source, id)
);
CREATE TABLE IF NOT EXISTS profile (question TEXT PRIMARY KEY, answer TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS documents (  -- 내 서류 원본. note: 뽑은 내용, confirmed 1: 내가 확인해 판단에 씀
    id INTEGER PRIMARY KEY, name TEXT, data BLOB, note TEXT, confirmed INTEGER DEFAULT 0, uploaded_at TEXT
);
CREATE TABLE IF NOT EXISTS prep (  -- 지원 준비. documents: [{name, note, kind, doc(내 서류 id), done}] JSON
    source TEXT, id TEXT, track TEXT, documents TEXT, draft TEXT, updated_at TEXT,
    PRIMARY KEY (source, id)
);"""
SCREEN_BATCH, SCREEN_PER_RUN = 100, 300  # 제목만 보고 가려내기: 한 번에 묶는 제목 수, 한 실행에 볼 제목 수
NOTICE_FILES = 3  # 공고 하나에서 Claude 로 글자를 옮길 이미지·스캔 파일 수
ASSESS_PER_RUN = 20  # 한 번 실행에 자격 판단할 공고 수 (건당 20~30초, 작업 스케줄러 10분 제한)
ASSESS_PARALLEL = 4  # 동시에 부르는 Claude 수
# 작업 스케줄러가 10분에 끊기 전에 카톡까지 보내도록: 수집 시작 후 이만큼 지나면 새 판단을 시작하지 않고 / 나온 것만 저장하고 넘어감 (초)
ASSESS_START_UNTIL, ASSESS_WAIT_UNTIL = 6 * 60, 8.5 * 60
# 처음 만들 때 넣는 '내 정보' 질문. 답이 비어 있으면 웹 '내 정보' 탭에 질문으로 보임
SKILLS_Q = "다룰 수 있는 개발 언어·프로그램·실무 기술은? (없으면 '없음')"
PROFILE_SEED = [SKILLS_Q, "출생 연도는?", "병역 사항은? (군필·면제·미필·해당 없음)", "최종 학력과 학위 취득일은?",
                "전공(학과)은?", "학위를 받은 학교는 국내인가요, 해외인가요?", "경력 사항은? (회사·기간·업무)",
                "보유 자격증은? (없으면 '없음')", "공인 어학 점수는? (없으면 '없음')",
                "주민등록상 주소지(시·도, 시·군·구)는?", "운전면허가 있나요?",
                "취업지원(보훈) 대상자인가요?", "장애인으로 등록되어 있나요?"]
MANUAL = "manual"  # 직접 붙여넣은 공고의 source
ATTACH_SOURCES = ("narailter", "alio", "cleaneye")
ATTACH_PER_RUN = 40  # 한 번 실행에 첨부를 받을 공고 수 (작업 스케줄러 10분 제한 안에서)
ATTACH_MIN_HITS = 2  # 첨부 본문은 길어서 키워드 하나로는 잡음이 많음 → 서로 다른 키워드 2개 이상
ATTACH_MARK = " (첨부)"
COMMON_RATE = 0.05  # 첨부의 5% 이상에 나오는 키워드는 상투어로 봄 (예: '전산' 22%, '홍보' 11%)
COLS = ["source", "id", "company", "title", "location", "keywords",
        "exp_min", "exp_max", "url", "posted_at", "deadline"]


def load_env(path=ROOT / ".env"):
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            k, sep, v = line.partition("=")
            if sep and not k.strip().startswith("#"):
                os.environ.setdefault(k.strip(), v.strip())


def load_config():
    # config.json은 개인 조건이라 git에 없음 — 처음엔 예시 파일로 시작
    path = CONFIG if CONFIG.exists() else ROOT / "config.example.json"
    return json.loads(path.read_text(encoding="utf-8"))


def save_config(cfg):
    CONFIG.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def connect(db_path=DB):
    db = sqlite3.connect(db_path)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    # relevant 1: 관심 분야 직무, 0: 단어만 나옴 / requirements: [{kind, name, level, have}] JSON
    # tracks: 모집 분야별 [{name, eligibility, reason}] JSON / fit: 해 온 일과 가까운 정도 1~5
    # closes: 공고문에 적힌 접수 마감일 (출처 API 의 마감일이 게시 종료일이라 더 늦은 경우가 있음)
    # chance·chance_reason: 현실적인 합격 가능성 (높음·보통·낮음)과 그 이유
    # brief: 카톡 표에 넣는 짧은 요약 {분야, 자격, 급여, 접수, 일정} JSON
    # jobs.screened: Claude 가 제목만 보고 고른 관심 분야 이름, '': 해당 없음, NULL: 아직 안 봄
    for table, col, kind in (("assessments", "relevant", "INTEGER"), ("assessments", "field", "TEXT"),
                             ("assessments", "duties", "TEXT"), ("assessments", "requirements", "TEXT"),
                             ("assessments", "tracks", "TEXT"), ("assessments", "fit", "INTEGER"),
                             ("assessments", "closes", "TEXT"), ("assessments", "brief", "TEXT"),
                             ("assessments", "chance", "TEXT"), ("assessments", "chance_reason", "TEXT"), ("jobs", "screened", "TEXT")):
        if col not in [c[1] for c in db.execute(f"PRAGMA table_info({table})")]:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
    return db


def match_hits(job, f, common=frozenset()):
    """조건 f 에 맞으면 걸린 포함 키워드 목록(포함 키워드가 없으면 []), 안 맞으면 None.
    common: 첨부 본문에 흔히 나오는 키워드 (common_keywords) — 이것만으로는 첨부 매칭으로 치지 않음."""
    picked = "screened" in job.keys() and bool(job["screened"]) and job["screened"] == f.get("name")
    if "source" in job.keys() and job["source"] == MANUAL:  # 내가 고른 공고라 지역·경력·제외 조건을 보지 않음
        return ["직접 추가"] if picked else None
    if f.get("companies"):  # 관심 기관 공고는 키워드·제외·지역·경력과 관계없이 통과
        co = [c for c in f["companies"] if c in (job["company"] or "")]
        if co:
            return [f"관심 기관 {c}" for c in co]
        if not f.get("include"):
            return None
    # 회사명은 키워드로 보지 않음: '과학기술정보통신부', '한국방송통신대학교' 같은 기관명이 키워드에 걸림
    text = f"{job['title']} {job['keywords'] or ''}".lower()
    hits = [k for k in f.get("include", []) if k.lower() in text]
    if f.get("include") and not hits and picked:
        hits = ["제목을 보고 찾음"]
    if f.get("include") and not hits:
        # 제목에 없으면 첨부 본문에서 (제외 키워드는 제목에만 적용: 본문엔 '전입' 같은 말이 흔함)
        body = (job["attach_text"] or "").lower() if "attach_text" in job.keys() else ""
        found = [k for k in f["include"] if _found(k, body)]
        if len(found) < ATTACH_MIN_HITS or all(k in common for k in found):
            return None
        hits = [k + ATTACH_MARK for k in found]
    if any(k.lower() in text for k in f.get("exclude", [])):
        return None
    loc = job["location"] or ""
    if f.get("locations") and "전국" not in loc and not any(l in loc for l in f["locations"]):
        return None
    # 요구 경력이 내 연차보다 많은 공고만 제외. 신입·경력 상한 공고는 경력자도 지원할 수 있어 통과
    years = f.get("career_years")
    if years is not None and job["exp_min"] is not None and years < job["exp_min"]:
        return None
    return hits


def _found(k, text):
    if re.fullmatch(r"[A-Za-z0-9 ]+", k):  # 영문 키워드는 단어 단위로 ('PD' 가 'pdf' 에 걸리지 않게)
        return re.search(rf"(?<![a-z]){re.escape(k.lower())}(?![a-z])", text) is not None
    return k.lower() in text


def matches(job, f, common=frozenset()):
    return match_hits(job, f, common) is not None


def refresh_common(db, filters):
    """포함 키워드 중 저장된 첨부 본문의 COMMON_RATE 이상에 나오는 것 ('전산', '홍보' 등 상투어). 계산해서 저장.
    전체 본문을 훑어 몇 초 걸리므로 수집·조건 저장 때만 계산하고 웹은 저장된 값을 씀."""
    texts = [r[0].lower() for r in db.execute("SELECT text FROM details WHERE text != ''")]
    kws = {k for f in filters for k in f.get("include", [])}
    common = sorted(k for k in kws if texts and sum(_found(k, t) for t in texts) >= COMMON_RATE * len(texts))
    db.execute("INSERT OR REPLACE INTO meta VALUES ('common_keywords', ?)", (json.dumps(common, ensure_ascii=False),))
    db.commit()
    return set(common)


def common_keywords(db):
    row = db.execute("SELECT value FROM meta WHERE key = 'common_keywords'").fetchone()
    return set(json.loads(row[0])) if row else set()


def with_text(db, rows):
    """공고 행들에 첨부 본문(attach_text)을 붙인 dict 목록."""
    def text(r):
        row = db.execute("SELECT text FROM details WHERE source = ? AND id = ?", (r["source"], r["id"])).fetchone()
        return row[0] if row else None
    return [{**dict(r), "attach_text": text(r)} for r in rows]


def fetch_attachments(db, filters, limit=ATTACH_PER_RUN):
    """첨부를 아직 안 받은 진행 중 공고의 첨부를 받아 본문을 저장하고 matched 를 다시 계산.
    조건에 맞는 공고만 원본 파일을 attachments/ 에 보관."""
    rows = db.execute(
        f"""SELECT * FROM jobs j WHERE source IN ({','.join('?' * len(ATTACH_SOURCES))})
            AND (deadline IS NULL OR deadline >= date('now', 'localtime'))
            AND NOT EXISTS (SELECT 1 FROM details d WHERE d.source = j.source AND d.id = j.id)
            ORDER BY matched DESC, first_seen DESC LIMIT ?""", (*ATTACH_SOURCES, limit)).fetchall()
    now = datetime.now(timezone.utc).isoformat()
    common = common_keywords(db)
    blocked = set()  # 요청이 많다고 막은(429) 출처: 저장하지 않고 다음 실행 때 이어서 받음
    for r in rows:
        job = dict(r)
        if job["source"] in blocked:
            continue
        try:
            files = attach.download(job)
        except Exception as e:  # shortcut: 실패한 공고는 다시 시도하지 않음, 일시 오류가 잦으면 재시도 횟수를 둘 것
            print(f"[첨부 실패] {job['source']} {job['id']}: {e}", file=sys.stderr)
            if getattr(e, "code", None) == 429:
                blocked.add(job["source"])
                continue
            files = []
        job["attach_text"] = "\n\n".join(f"=== {n} ===\n{attach.extract(n, d)}" for n, d in files)
        matched = any(matches(job, f, common) for f in filters)
        db.execute("INSERT OR REPLACE INTO details (source, id, fetched_at, text) VALUES (?, ?, ?, ?)",
                   (job["source"], job["id"], now, job["attach_text"]))
        db.executemany("INSERT OR REPLACE INTO attachments VALUES (?, ?, ?, ?)",
                       [(job["source"], job["id"], n, attach.save(job, n, d) if matched else None) for n, d in files])
        db.execute("UPDATE jobs SET matched = ? WHERE source = ? AND id = ?", (int(matched), job["source"], job["id"]))
        db.commit()
    # 마감 지난 공고의 본문은 지움 (DB 크기 관리). 요약은 남김
    db.execute("""UPDATE details SET text = NULL WHERE text IS NOT NULL AND EXISTS (SELECT 1 FROM jobs j
                  WHERE j.source = details.source AND j.id = details.id AND j.deadline < date('now', '-7 days'))""")
    db.commit()
    if rows:
        refresh_common(db, filters)
    return len(rows)


def profile(db):
    """[(질문, 답)] — 답한 것과, 서류에서 뽑아 내가 확인한 내용."""
    return [tuple(r) for r in db.execute(
        """SELECT question, answer FROM profile WHERE answer IS NOT NULL AND answer != ''
           UNION ALL SELECT '서류로 확인된 내용:', note FROM documents WHERE confirmed = 1 AND note != ''""")]


def rejudge_open(db):
    """내 정보가 바뀜 → 진행 중인 관련 공고를 다음 수집 때 다시 판단. 새 판단이 나올 때까지 화면에는 이전 판단을 보여줌."""
    db.execute("""UPDATE assessments SET assessed_at = NULL WHERE relevant = 1 AND EXISTS (
                  SELECT 1 FROM jobs j WHERE j.source = assessments.source AND j.id = assessments.id
                  AND (j.deadline IS NULL OR j.deadline >= date('now', 'localtime')))""")


def ensure_profile(db):
    db.executemany("INSERT OR IGNORE INTO profile (question) VALUES (?)", [(q,) for q in PROFILE_SEED])
    db.commit()


def assess_jobs(db, filters, limit=ASSESS_PER_RUN, started=None):
    """조건에 맞는 진행 중 공고 중 아직 판단하지 않은 것을 요약 + 자격 판단 + 필요 역량 추출 (알림 안 보낸 것 먼저).
    Claude 가 물은 새 질문은 '내 정보'에 빈 답으로 추가."""
    ensure_profile(db)
    rows = db.execute(
        f"""SELECT j.*, d.text FROM jobs j JOIN details d USING (source, id)
            WHERE j.matched = 1 AND (j.deadline IS NULL OR j.deadline >= date('now', 'localtime'))
            AND NOT EXISTS (SELECT 1 FROM hidden h WHERE h.source = j.source AND h.id = j.id)
            AND NOT EXISTS (SELECT 1 FROM assessments a WHERE a.source = j.source AND a.id = j.id AND a.assessed_at IS NOT NULL)
            ORDER BY j.notified, j.first_seen DESC LIMIT ?""", (limit,)).fetchall()
    interests = interest_names(filters)
    started = started or time.monotonic()
    # DB 는 이 스레드에서만 씀. 질문·역량 이름은 하나 저장할 때마다 새로 읽어 같은 뜻이 다른 말로 쌓이지 않게 함
    known = lambda: ([q for (q,) in db.execute("SELECT question FROM profile")], skill_names(db))
    me, now = profile(db), [known()]
    def work(r):
        if time.monotonic() - started > ASSESS_START_UNTIL:
            return None  # 남은 공고는 다음 실행 때
        asked, names = now[0]
        return _assess(dict(r), me, asked, interests, names)
    done = 0
    ex = ThreadPoolExecutor(ASSESS_PARALLEL)
    try:
        jobs = {ex.submit(work, r): r for r in rows}
        for f in as_completed(jobs, timeout=max(1, started + ASSESS_WAIT_UNTIL - time.monotonic())):
            r = jobs[f]
            try:
                text, res = f.result() or (r["text"], None)
            except Exception as e:  # 공고 하나 때문에 나머지 판단이 멈추지 않게
                print(f"[판단 실패] {r['id']}: {e}", file=sys.stderr)
                continue
            if text != r["text"]:  # 이미지 공고문을 새로 읽음
                db.execute("UPDATE details SET text = ? WHERE source = ? AND id = ?", (text, r["source"], r["id"]))
                db.commit()
            if res:  # 실패한 공고는 다음 실행 때 다시 시도
                _save_assessment(db, dict(r), res, filters)
                now[0] = known()
                done += 1
    except TimeoutError:
        print("[자격 판단] 시간이 다 되어 나머지는 다음 실행 때", file=sys.stderr)
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    return done


def _assess(job, me, asked, interests, names):
    """(첨부 본문, 판단). 판단은 실패하면 None."""
    job["text"] = _read_notices(job)
    posting = posting_text(job)
    return job["text"], posting and summary.assess(job, posting, me, asked, interests, names)


def posting_text(job):
    """공고 페이지와 첨부 본문을 합친 글자. 읽은 게 없으면 None. job 에는 text(첨부 본문)가 있어야 함."""
    if job["source"] == MANUAL:
        return job["text"]
    try:
        page = attach.page_text(job)
    except Exception as e:
        print(f"[공고 페이지 실패] {job['id']}: {e}", file=sys.stderr)
        if not job["text"]:
            return None  # 읽은 게 없으면 판단하지 않고 다음 실행 때 다시
        page = ""
    return f"=== 공고 페이지 ===\n{page}\n\n{job['text'] or ''}"


def _read_notices(job):
    """공고문이 이미지나 스캔 PDF 라 글자를 못 읽었으면 다시 받아 Claude 로 옮겨 적은 본문. 실패하면 원래 본문 그대로."""
    text = job["text"]
    names = attach.unread(text)[:NOTICE_FILES] if job["source"] in ATTACH_SOURCES else []
    if not names:
        return text
    try:
        files = dict(attach.download(job))
    except Exception as e:
        print(f"[공고문 이미지 실패] {job['id']}: {e}", file=sys.stderr)
        return text
    for n in names:
        try:
            got = summary.read_notice(n, files[n]) or "(글자 없음)"
        except (KeyError, ValueError):
            got = "(읽을 수 없는 파일)"  # 다시 해도 안 되는 것이라 표시해 두고 넘어감
        except RuntimeError as e:
            print(f"[공고문 이미지 실패] {job['id']} {n}: {e}", file=sys.stderr)
            continue
        text = text.replace(f"=== {n} ===", f"=== {n} ===\n{got[:attach.MAX_TEXT]}", 1)
    return text


def interest_names(filters):
    return [f["name"] for f in filters if f.get("include")]


def screen_titles(db, filters, limit=SCREEN_PER_RUN):
    """키워드에 안 걸린 진행 중 공고를 제목만 Claude 에 묶어 보여주고, 관심 분야 직무면 조건에 맞는 것으로 바꿈."""
    interests = interest_names(filters)
    rows = [dict(r) for r in db.execute(
        """SELECT * FROM jobs WHERE matched = 0 AND screened IS NULL
           AND (deadline IS NULL OR deadline >= date('now', 'localtime')) ORDER BY first_seen DESC LIMIT ?""", (limit,))]
    if not rows or not interests:
        return 0
    db.execute("INSERT OR IGNORE INTO meta VALUES ('interests', ?)", (json.dumps(interests, ensure_ascii=False),))
    def ask(batch):
        try:
            return summary.screen([(r["company"], html.unescape(r["title"])) for r in batch], interests)
        except RuntimeError as e:
            print(f"[제목 확인 실패] {e}", file=sys.stderr)
            return None  # 다음 실행 때 다시
    batches = [rows[i:i + SCREEN_BATCH] for i in range(0, len(rows), SCREEN_BATCH)]
    found = 0
    with ThreadPoolExecutor(ASSESS_PARALLEL) as ex:
        for batch, picked in zip(batches, ex.map(ask, batches)):
            if picked is None:
                continue
            for i, r in enumerate(batch):
                r["screened"] = picked.get(i, "")
                hit = bool(r["screened"]) and any(matches(r, f) for f in filters)  # 제외·지역·경력 조건은 그대로 적용
                found += hit
                db.execute("UPDATE jobs SET screened = ?, matched = ? WHERE source = ? AND id = ?",
                           (r["screened"], int(hit), r["source"], r["id"]))
    db.commit()
    return found


def add_manual(db, info, text, url, res, filters):
    """직접 붙여넣은 공고를 저장하고 id 를 돌려줌. 카톡 알림은 보내지 않음."""
    job_id = uuid.uuid4().hex[:12]
    now = datetime.now(timezone.utc).isoformat()
    names = interest_names(filters)
    field = res["field"] if res["field"] in names else names[0] if names else ""
    db.execute("""INSERT INTO jobs (source, id, company, title, location, url, posted_at, deadline, first_seen, matched, notified, screened)
                  VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?)""",
               (MANUAL, job_id, info["company"] or "회사 이름 없음", info["title"] or "제목 없음", info["location"], url,
                datetime.now().date().isoformat(), info["deadline"], now, field))
    db.execute("INSERT INTO details (source, id, fetched_at, text) VALUES (?, ?, ?, ?)", (MANUAL, job_id, now, text))
    _save_assessment(db, {"source": MANUAL, "id": job_id, "company": info["company"] or ""}, res, filters)
    return job_id


def skill_names(db, limit=100):
    """지금까지 뽑은 역량 이름 (많이 나온 순) — Claude 가 같은 이름을 다시 쓰게 해서 합산이 되도록."""
    return [n for (n,) in db.execute(
        """SELECT json_extract(value, '$.name') n FROM assessments, json_each(assessments.requirements)
           GROUP BY n ORDER BY COUNT(*) DESC, n LIMIT ?""", (limit,))]


def _save_assessment(db, job, res, filters):
    dump = lambda v: json.dumps(v, ensure_ascii=False)
    now = datetime.now(timezone.utc).isoformat()
    db.execute("UPDATE details SET summary = ? WHERE source = ? AND id = ?", (res["summary"], job["source"], job["id"]))
    # 관심 기관과 직접 추가한 공고는 항상 관련
    watched = job["source"] == MANUAL or any(c in job["company"] for f in filters for c in f.get("companies", []))
    db.execute("""INSERT OR REPLACE INTO assessments (source, id, eligibility, reason, questions, assessed_at,
                                                      relevant, field, duties, requirements, tracks, fit, closes, brief,
                                                      chance, chance_reason)
                  VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
               (job["source"], job["id"], res["eligibility"], res["reason"], dump(res["questions"]), now,
                int(res["relevant"] or watched), res["field"], res["duties"], dump(res["requirements"]), dump(res["tracks"]), res["fit"], res["deadline"], dump(res["brief"]),
                res["chance"], res["chance_reason"]))
    db.executemany("INSERT OR IGNORE INTO profile (question) VALUES (?)", [(q,) for q in res["questions"]])
    db.commit()


def answer(db, question, text):
    """'내 정보' 답 저장. 판단이 '확인 필요'였던 공고와 이 질문을 물은 공고는 다음 수집 때 다시 판단.
    이미 있던 답(예: 자격증 취득)이나 보유 기술을 바꾸면 진행 중인 관련 공고를 모두 다시 판단."""
    old = db.execute("SELECT answer FROM profile WHERE question = ?", (question,)).fetchone()
    if old and (old[0] or question == SKILLS_Q) and old[0] != (text.strip() or None):
        rejudge_open(db)
    db.execute("INSERT OR REPLACE INTO profile VALUES (?, ?, ?)",
               (question, text.strip() or None, datetime.now(timezone.utc).isoformat()))
    db.execute("""DELETE FROM assessments WHERE eligibility = '확인 필요'
                  OR EXISTS (SELECT 1 FROM json_each(assessments.questions) WHERE value = ?)""", (question,))
    db.commit()


def add_assessment(db, jobs):
    """각 job 에 summary, eligibility, reason, questions, brief, chance, chance_reason 을 채움 (카톡 메시지용)."""
    for j in jobs:
        row = db.execute("""SELECT d.summary, a.eligibility, a.reason, a.questions, a.brief, a.chance, a.chance_reason FROM jobs j
                            LEFT JOIN details d USING (source, id) LEFT JOIN assessments a USING (source, id)
                            WHERE j.source = ? AND j.id = ?""", (j["source"], j["id"])).fetchone()
        j.update(summary=row["summary"], eligibility=row["eligibility"], reason=row["reason"],
                 questions=json.loads(row["questions"] or "[]"), brief=json.loads(row["brief"] or "{}"),
                 chance=row["chance"], chance_reason=row["chance_reason"])


def _norm(s):
    return re.sub(r"\(재\)|\(주\)|재단법인|주식회사|\W", "", html.unescape(s or ""))


def _title_core(j):
    return re.sub("공개|채용|모집|공고|직원|계약직", "", _norm(j["title"]).replace(_norm(j["company"]), ""))


def same_posting(a, b):
    """다른 출처에 올라온 같은 공고인가 (기관·마감일은 이미 같다고 보고 제목만 비교).
    놓치는 것보다 두 번 보이는 게 나아서, 한쪽 제목이 다른 쪽에 그대로 들어갈 때만 같다고 봄."""
    x, y = sorted((_title_core(a), _title_core(b)), key=len)
    return x == y or (len(x) >= 6 and x in y)


def store(db, jobs, filters):
    """새 공고만 넣는다. 이미 있는 (source, id)는 무시. 조건 중 하나라도 맞으면 matched.
    다른 출처에서 먼저 저장한 같은 공고면 넣지 않는다."""
    now = datetime.now(timezone.utc).isoformat()
    known, by_org = set(), {}
    for r in db.execute("SELECT source, id, company, title, deadline FROM jobs"):
        known.add((r["source"], r["id"]))
        by_org.setdefault((_norm(r["company"]), r["deadline"]), []).append(r)
    for j in jobs:
        if (j["source"], j["id"]) in known:
            continue
        others = by_org.setdefault((_norm(j["company"]), j["deadline"]), [])
        if j["deadline"] and any(o["source"] != j["source"] and same_posting(j, o) for o in others):
            continue
        others.append(j)
        db.execute(
            f"INSERT OR IGNORE INTO jobs ({','.join(COLS)}, first_seen, matched) "
            f"VALUES ({','.join('?' * len(COLS))}, ?, ?)",
            [j.get(c) for c in COLS] + [now, int(any(matches(j, f) for f in filters))],
        )
    db.commit()


def rematch(db, filters):
    """조건이 바뀌면 저장된 공고 전체의 matched 를 다시 계산."""
    common = refresh_common(db, filters)  # 포함 키워드가 바뀌었을 수 있음
    names = interest_names(filters)
    marks = ",".join("?" * len(names))
    db.execute(f"UPDATE jobs SET screened = ? WHERE source = ? AND screened NOT IN ({marks})", (names[0] if names else "", MANUAL, *names))
    old = db.execute("SELECT value FROM meta WHERE key = 'interests'").fetchone()
    if old and set(json.loads(old[0])) != set(names):  # 관심 분야가 바뀌면 제목을 다시 봄 (아직 유효한 결과는 남김)
        db.execute(f"UPDATE jobs SET screened = NULL WHERE source != ? AND screened NOT IN ({marks})", (MANUAL, *names))
    db.execute("INSERT OR REPLACE INTO meta VALUES ('interests', ?)", (json.dumps(names, ensure_ascii=False),))
    rows = with_text(db, db.execute("SELECT * FROM jobs").fetchall())
    db.executemany("UPDATE jobs SET matched = ? WHERE source = ? AND id = ?",
                   [(int(any(matches(r, f, common) for f in filters)), r["source"], r["id"]) for r in rows])
    db.commit()


def pending(db):
    return with_text(db, db.execute(
        """SELECT * FROM jobs j WHERE matched = 1 AND notified = 0
           AND NOT EXISTS (SELECT 1 FROM hidden h WHERE h.source = j.source AND h.id = j.id)
           AND NOT EXISTS (SELECT 1 FROM assessments a WHERE a.source = j.source AND a.id = j.id AND a.relevant = 0)
           -- 공고문이 있는데 아직 판단 전이면 판단(관련 여부)이 나올 때까지 알림 보류
           -- shortcut: Claude 판단이 계속 실패하면 알림도 계속 보류됨 (collect.log 의 [판단 실패]), 잦으면 기한 두기
           AND NOT EXISTS (SELECT 1 FROM details d WHERE d.source = j.source AND d.id = j.id AND d.text IS NOT NULL
                           AND NOT EXISTS (SELECT 1 FROM assessments a WHERE a.source = j.source AND a.id = j.id))
           -- 클린아이는 다운로드 한도 때문에 공고문을 늦게 받을 수 있어, 받을 때까지 보류
           AND NOT (j.source = 'cleaneye' AND (j.deadline IS NULL OR j.deadline >= date('now', 'localtime'))
                    AND NOT EXISTS (SELECT 1 FROM details d WHERE d.source = j.source AND d.id = j.id))
           ORDER BY posted_at DESC"""))


def main(db_path=DB):
    """한 번 수집. 결과 요약을 돌려준다 (웹의 '지금 수집' 버튼도 이걸 부름)."""
    started = time.monotonic()
    load_env()
    cfg = load_config()
    db = connect(db_path)
    errors = {}
    before = db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    for src in SOURCES:
        try:  # 출처 하나가 실패해도 나머지는 계속
            store(db, src.fetch(cfg), cfg["filter"])
        except Exception as e:
            errors[src.__name__.split(".")[-1]] = str(e)
            print(f"[{src.__name__}] 실패: {e}", file=sys.stderr)
    added = db.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] - before
    try:  # 첨부보다 먼저: 여기서 고른 공고의 첨부를 우선 받고 원본도 보관
        print(f"제목에서 찾음 {screen_titles(db, cfg['filter'])}건")
    except Exception as e:
        errors["screen"] = str(e)
        print(f"[제목 확인] 실패: {e}", file=sys.stderr)
    try:
        print(f"첨부 확인 {fetch_attachments(db, cfg['filter'])}건")
    except Exception as e:  # 첨부 단계가 실패해도 제목 매칭 알림은 나감
        errors["attachments"] = str(e)
        print(f"[첨부] 실패: {e}", file=sys.stderr)
    try:  # 요약·자격 판단은 카톡이 꺼져 있어도 만들어 웹에 보여줌
        print(f"자격 판단 {assess_jobs(db, cfg['filter'], started=started)}건")
    except Exception as e:
        errors["assess"] = str(e)
        print(f"[자격 판단] 실패: {e}", file=sys.stderr)
    new = pending(db)
    print(f"새로 저장 {added}건, 조건에 맞는 미알림 {len(new)}건")
    add_assessment(db, new)

    # 카톡이 꺼져 있으면 notified 를 건드리지 않음 → 켜면 쌓인 것을 보냄
    if new and cfg.get("notify", {}).get("kakao"):
        common = common_keywords(db)
        for j in new:
            j["hits"] = [h for f in cfg["filter"] for h in (match_hits(j, f, common) or [])]
        sent = kakao.send_jobs(new)  # 실패하면 예외 → 못 보낸 공고는 notified 0 → 다음 실행 때 다시
        db.executemany("UPDATE jobs SET notified = 1 WHERE source = ? AND id = ?",
                       [(j["source"], j["id"]) for j in sent])
        db.commit()
        print(f"카톡 알림 {len(sent)}건")
    return {"added": added, "matched_unnotified": len(new), "errors": errors}


if __name__ == "__main__":
    if sys.stdout is None:  # pythonw(작업 스케줄러, 창 없음)로 실행되면 출력을 로그 파일로
        sys.stdout = sys.stderr = open(ROOT / "collect.log", "a", encoding="utf-8", buffering=1)
        print(f"--- {datetime.now():%Y-%m-%d %H:%M}")
    main()
