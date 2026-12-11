"""웹 API + 빌드된 React 화면. 실행: python server.py → http://127.0.0.1:8765"""
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import collect

STATUSES = ["관심", "지원함", "서류합격", "면접", "최종합격", "탈락"]
DIST = Path(__file__).parent / "web" / "dist"

app = FastAPI()
collect_lock = threading.Lock()


class Filter(BaseModel):
    name: str = Field(min_length=1)
    include: list[str] = []
    exclude: list[str] = []
    locations: list[str] = []
    career_years: int | None = Field(default=None, ge=0, le=50)


class Notify(BaseModel):
    kakao: bool = False


class Saramin(BaseModel):
    keywords: list[str] = []


class Config(BaseModel):
    notify: Notify = Notify()
    filter: list[Filter]
    saramin: Saramin = Saramin()


class Application(BaseModel):
    status: Literal["관심", "지원함", "서류합격", "면접", "최종합격", "탈락"] | None = None
    memo: str = Field(default="", max_length=5000)


@app.get("/api/jobs")
def jobs(include_closed: bool = False):
    """마감 안 된 공고 + 지원 관리 중인 공고. 검색·필터는 화면에서."""
    filters = collect.load_config()["filter"]
    db = collect.connect()
    rows = db.execute(
        """SELECT j.*, a.status, a.memo, h.id IS NOT NULL AS hidden FROM jobs j
           LEFT JOIN applications a ON a.source = j.source AND a.id = j.id
           LEFT JOIN hidden h ON h.source = j.source AND h.id = j.id
           WHERE ? OR a.status IS NOT NULL OR j.deadline IS NULL OR j.deadline >= ?
           ORDER BY j.posted_at DESC""",
        (include_closed, date.today().isoformat())).fetchall()
    out = []
    for r in rows:
        hits = ((f["name"], collect.match_hits(r, f)) for f in filters)
        # profiles: 맞은 조건과, 그 조건에서 걸린 포함 키워드 (왜 걸렸는지)
        out.append({**dict(r), "hidden": bool(r["hidden"]),
                    "profiles": [{"name": n, "hits": h} for n, h in hits if h is not None]})
    return out


class Hidden(BaseModel):
    hidden: bool


@app.put("/api/jobs/{source}/{job_id}/hidden")
def set_hidden(source: str, job_id: str, body: Hidden):
    """관심없음: 목록에서 숨기고 카톡 알림에서도 뺌."""
    db = collect.connect()
    if not db.execute("SELECT 1 FROM jobs WHERE source = ? AND id = ?", (source, job_id)).fetchone():
        raise HTTPException(404, "공고 없음")
    if body.hidden:
        db.execute("INSERT OR IGNORE INTO hidden VALUES (?, ?, ?)",
                   (source, job_id, datetime.now(timezone.utc).isoformat()))
    else:
        db.execute("DELETE FROM hidden WHERE source = ? AND id = ?", (source, job_id))
    db.commit()
    return {"ok": True}


@app.put("/api/applications/{source}/{job_id}")
def set_application(source: str, job_id: str, body: Application):
    db = collect.connect()
    if not db.execute("SELECT 1 FROM jobs WHERE source = ? AND id = ?", (source, job_id)).fetchone():
        raise HTTPException(404, "공고 없음")
    if body.status is None and not body.memo:
        db.execute("DELETE FROM applications WHERE source = ? AND id = ?", (source, job_id))
    else:
        db.execute("INSERT OR REPLACE INTO applications VALUES (?, ?, ?, ?, ?)",
                   (source, job_id, body.status, body.memo, datetime.now(timezone.utc).isoformat()))
    db.commit()
    return {"ok": True}


@app.get("/api/config")
def get_config():
    return collect.load_config()


@app.put("/api/config")
def put_config(cfg: Config):
    data = cfg.model_dump()
    collect.save_config(data)
    collect.rematch(collect.connect(), data["filter"])
    return data


@app.post("/api/collect")
def run_collect():
    if not collect_lock.acquire(blocking=False):
        raise HTTPException(409, "이미 수집 중입니다")
    try:
        return collect.main()
    finally:
        collect_lock.release()


@app.get("/api/statuses")
def statuses():
    return STATUSES


if DIST.exists():  # npm run build 결과가 있으면 같은 주소에서 화면도 제공
    app.mount("/", StaticFiles(directory=DIST, html=True), name="web")


if __name__ == "__main__":
    import sys
    import uvicorn
    if sys.stdout is None:  # pythonw(작업 스케줄러, 창 없음)로 실행되면 출력을 로그 파일로
        sys.stdout = sys.stderr = open(Path(__file__).parent / "server.log", "a", encoding="utf-8")
    uvicorn.run(app, host="127.0.0.1", port=8765)  # 내 PC에서만 접속 (인증 없음)
