"""공고 수집 → 저장 → 조건 필터 → 새 공고 카톡 알림. 작업 스케줄러로 주기 실행."""
import os
import sqlite3
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import kakao
from sources import alio, narailter, saramin

ROOT = Path(__file__).parent
SOURCES = [saramin, alio, narailter]

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    source TEXT, id TEXT, company TEXT, title TEXT, location TEXT, keywords TEXT,
    exp_min INTEGER, exp_max INTEGER, url TEXT, posted_at TEXT, deadline TEXT,
    first_seen TEXT, matched INTEGER, notified INTEGER DEFAULT 0,
    PRIMARY KEY (source, id)
)"""
COLS = ["source", "id", "company", "title", "location", "keywords",
        "exp_min", "exp_max", "url", "posted_at", "deadline"]


def load_env(path=ROOT / ".env"):
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            k, sep, v = line.partition("=")
            if sep and not k.strip().startswith("#"):
                os.environ.setdefault(k.strip(), v.strip())


def matches(job, f):
    # 회사명은 보지 않음: '과학기술정보통신부', '한국방송통신대학교' 같은 기관명이 키워드에 걸림
    text = f"{job['title']} {job.get('keywords', '')}".lower()
    if f.get("include") and not any(k.lower() in text for k in f["include"]):
        return False
    if any(k.lower() in text for k in f.get("exclude", [])):
        return False
    if f.get("locations") and "전국" not in job["location"] and not any(l in job["location"] for l in f["locations"]):
        return False
    years = f.get("career_years")
    if years is not None:
        if job["exp_min"] is not None and years < job["exp_min"]:
            return False
        if job["exp_max"] is not None and years > job["exp_max"]:
            return False
    return True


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


def pending(db):
    db.row_factory = sqlite3.Row
    return [dict(r) for r in db.execute(
        "SELECT * FROM jobs WHERE matched = 1 AND notified = 0 ORDER BY posted_at DESC")]


def main(db_path=ROOT / "jobs.db"):
    load_env()
    cfg = tomllib.loads((ROOT / "config.toml").read_text(encoding="utf-8"))
    db = sqlite3.connect(db_path)
    db.execute(SCHEMA)

    for src in SOURCES:
        try:  # 출처 하나가 실패해도 나머지는 계속
            store(db, src.fetch(cfg), cfg["filter"])
        except Exception as e:
            print(f"[{src.__name__}] 실패: {e}", file=sys.stderr)

    new = pending(db)
    if not new:
        print("새로 맞는 공고 없음")
        return
    kakao.send_jobs(new)  # 실패하면 예외 → notified 그대로 0 → 다음 실행 때 다시 보냄
    db.executemany("UPDATE jobs SET notified = 1 WHERE source = ? AND id = ?",
                   [(j["source"], j["id"]) for j in new])
    db.commit()
    print(f"새 공고 {len(new)}건 알림")


if __name__ == "__main__":
    if sys.stdout is None:  # pythonw(작업 스케줄러, 창 없음)로 실행되면 출력을 로그 파일로
        sys.stdout = sys.stderr = open(ROOT / "collect.log", "a", encoding="utf-8")
        print(f"--- {datetime.now():%Y-%m-%d %H:%M}")
    main()
