"""공고 수집 → 저장 → 조건 필터 → 새 공고 카톡 알림. 작업 스케줄러로 주기 실행."""
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import kakao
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
);"""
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


def match_hits(job, f):
    """조건 f 에 맞으면 걸린 포함 키워드 목록(포함 키워드가 없으면 []), 안 맞으면 None."""
    # 회사명은 보지 않음: '과학기술정보통신부', '한국방송통신대학교' 같은 기관명이 키워드에 걸림
    text = f"{job['title']} {job['keywords'] or ''}".lower()
    hits = [k for k in f.get("include", []) if k.lower() in text]
    if f.get("include") and not hits:
        return None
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


def matches(job, f):
    return match_hits(job, f) is not None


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
    rows = db.execute("SELECT * FROM jobs").fetchall()
    db.executemany("UPDATE jobs SET matched = ? WHERE source = ? AND id = ?",
                   [(int(any(matches(r, f) for f in filters)), r["source"], r["id"]) for r in rows])
    db.commit()


def pending(db):
    return [dict(r) for r in db.execute(
        """SELECT * FROM jobs j WHERE matched = 1 AND notified = 0
           AND NOT EXISTS (SELECT 1 FROM hidden h WHERE h.source = j.source AND h.id = j.id)
           ORDER BY posted_at DESC""")]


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
    new = pending(db)
    print(f"새로 저장 {added}건, 조건에 맞는 미알림 {len(new)}건")

    # 카톡이 꺼져 있으면 notified 를 건드리지 않음 → 켜면 쌓인 것을 한 통으로 보냄
    if new and cfg.get("notify", {}).get("kakao"):
        kakao.send_jobs(new)  # 실패하면 예외 → notified 그대로 0 → 다음 실행 때 다시 보냄
        db.executemany("UPDATE jobs SET notified = 1 WHERE source = ? AND id = ?",
                       [(j["source"], j["id"]) for j in new])
        db.commit()
        print(f"카톡 알림 {len(new)}건")
    return {"added": added, "matched_unnotified": len(new), "errors": errors}


if __name__ == "__main__":
    if sys.stdout is None:  # pythonw(작업 스케줄러, 창 없음)로 실행되면 출력을 로그 파일로
        sys.stdout = sys.stderr = open(ROOT / "collect.log", "a", encoding="utf-8")
        print(f"--- {datetime.now():%Y-%m-%d %H:%M}")
    main()
