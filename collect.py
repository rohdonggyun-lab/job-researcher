"""공고 수집 → 저장 → 조건 필터 → 새 공고 카톡 알림. 작업 스케줄러로 주기 실행."""
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import attach
import kakao
import summary
from sources import alio, narailter, saramin

ROOT = Path(__file__).parent
CONFIG = ROOT / "config.json"
DB = ROOT / "jobs.db"
SOURCES = [saramin, alio, narailter]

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
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);"""
ATTACH_SOURCES = ("narailter", "alio")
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
    return db


def match_hits(job, f, common=frozenset()):
    """조건 f 에 맞으면 걸린 포함 키워드 목록(포함 키워드가 없으면 []), 안 맞으면 None.
    common: 첨부 본문에 흔히 나오는 키워드 (common_keywords) — 이것만으로는 첨부 매칭으로 치지 않음."""
    # 회사명은 보지 않음: '과학기술정보통신부', '한국방송통신대학교' 같은 기관명이 키워드에 걸림
    text = f"{job['title']} {job['keywords'] or ''}".lower()
    hits = [k for k in f.get("include", []) if k.lower() in text]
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
    years = f.get("career_years")
    if years is not None:
        if job["exp_min"] is not None and years < job["exp_min"]:
            return None
        if job["exp_max"] is not None and years > job["exp_max"]:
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
    texts = dict(((r[0], r[1]), r[2]) for r in db.execute("SELECT source, id, text FROM details"))
    return [{**dict(r), "attach_text": texts.get((r["source"], r["id"]))} for r in rows]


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
    for r in rows:
        job = dict(r)
        try:
            files = attach.download(job)
        except Exception as e:  # shortcut: 실패한 공고는 다시 시도하지 않음, 일시 오류가 잦으면 재시도 횟수를 둘 것
            print(f"[첨부 실패] {job['source']} {job['id']}: {e}", file=sys.stderr)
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


def summarize_pending(db, jobs):
    """알림 보낼 공고 중 첨부 본문이 있고 요약이 없는 것을 요약해 저장하고, 각 job 에 summary 를 채움."""
    for j in jobs:
        row = db.execute("SELECT text, summary FROM details WHERE source = ? AND id = ?", (j["source"], j["id"])).fetchone()
        if row and row["text"] and not row["summary"]:
            s = summary.summarize(j, row["text"])
            if s:
                db.execute("UPDATE details SET summary = ? WHERE source = ? AND id = ?", (s, j["source"], j["id"]))
                db.commit()
            j["summary"] = s
        else:
            j["summary"] = row["summary"] if row else None


def store(db, jobs, filters):
    """새 공고만 넣는다. 이미 있는 (source, id)는 무시. 조건 중 하나라도 맞으면 matched."""
    now = datetime.now(timezone.utc).isoformat()
    for j in jobs:
        db.execute(
            f"INSERT OR IGNORE INTO jobs ({','.join(COLS)}, first_seen, matched) "
            f"VALUES ({','.join('?' * len(COLS))}, ?, ?)",
            [j.get(c) for c in COLS] + [now, int(any(matches(j, f) for f in filters))],
        )
    db.commit()


def rematch(db, filters):
    """조건이 바뀌면 저장된 공고 전체의 matched 를 다시 계산."""
    common = refresh_common(db, filters)  # 포함 키워드가 바뀌었을 수 있음
    rows = with_text(db, db.execute("SELECT * FROM jobs").fetchall())
    db.executemany("UPDATE jobs SET matched = ? WHERE source = ? AND id = ?",
                   [(int(any(matches(r, f, common) for f in filters)), r["source"], r["id"]) for r in rows])
    db.commit()


def pending(db):
    return with_text(db, db.execute(
        """SELECT * FROM jobs j WHERE matched = 1 AND notified = 0
           AND NOT EXISTS (SELECT 1 FROM hidden h WHERE h.source = j.source AND h.id = j.id)
           ORDER BY posted_at DESC"""))


def main(db_path=DB):
    """한 번 수집. 결과 요약을 돌려준다 (웹의 '지금 수집' 버튼도 이걸 부름)."""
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
    try:
        print(f"첨부 확인 {fetch_attachments(db, cfg['filter'])}건")
    except Exception as e:  # 첨부 단계가 실패해도 제목 매칭 알림은 나감
        errors["attachments"] = str(e)
        print(f"[첨부] 실패: {e}", file=sys.stderr)
    new = pending(db)
    print(f"새로 저장 {added}건, 조건에 맞는 미알림 {len(new)}건")
    summarize_pending(db, new)  # 요약은 카톡이 꺼져 있어도 만들어 웹에 보여줌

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
        sys.stdout = sys.stderr = open(ROOT / "collect.log", "a", encoding="utf-8")
        print(f"--- {datetime.now():%Y-%m-%d %H:%M}")
    main()
