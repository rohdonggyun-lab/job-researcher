"""웹 API + 빌드된 React 화면. 실행: python server.py → http://127.0.0.1:8765"""
import base64
import binascii
import json
import re
import threading
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import quote, unquote

from fastapi import FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import attach
import collect
import summary

STATUSES = ["관심", "지원함", "서류합격", "면접", "최종합격", "탈락"]
ROOT = Path(__file__).parent
DIST = ROOT / "web" / "dist"

app = FastAPI()
collect_lock = threading.Lock()


class Filter(BaseModel):
    name: str = Field(min_length=1)
    include: list[str] = []
    exclude: list[str] = []
    locations: list[str] = []
    companies: list[str] = []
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
    summaries = {(s, i): t for s, i, t in db.execute("SELECT source, id, summary FROM details WHERE summary IS NOT NULL")}
    judged = {(r["source"], r["id"]): {"eligibility": r["eligibility"], "reason": r["reason"],
                                       "questions": json.loads(r["questions"] or "[]"),
                                       "field": r["field"], "duties": r["duties"],
                                       "requirements": json.loads(r["requirements"] or "[]"),
                                       "tracks": json.loads(r["tracks"] or "[]"), "fit": r["fit"]}
              for r in db.execute("SELECT * FROM assessments")}
    # Claude 가 관심 분야 직무가 아니라고 본 공고 (키워드가 공고문에 나오기만 함) → 조건에 안 맞는 것으로 표시
    unrelated = {tuple(r) for r in db.execute("SELECT source, id FROM assessments WHERE relevant = 0")}
    closes = {(s, i): d for s, i, d in db.execute("SELECT source, id, closes FROM assessments WHERE closes IS NOT NULL")}
    files = {}
    for s, i, name, path in db.execute("SELECT * FROM attachments ORDER BY name"):
        files.setdefault((s, i), []).append({"name": name, "saved": path is not None})
    out = []
    common = collect.common_keywords(db)
    # 첨부 본문 매칭은 느려서(전체 수 초) matched 로 이미 맞는다고 계산된 공고만 본문을 붙여 이유를 다시 구함
    rows = collect.with_text(db, [r for r in rows if r["matched"]]) + [{**dict(r), "attach_text": None} for r in rows if not r["matched"]]
    rows.sort(key=lambda r: r["posted_at"] or "", reverse=True)
    for r in rows:
        key = (r["source"], r["id"])
        hits = () if key in unrelated else ((f["name"], collect.match_hits(r, f, common)) for f in filters)
        # profiles: 맞은 조건과, 그 조건에서 걸린 포함 키워드 (왜 걸렸는지)
        out.append({**{k: v for k, v in r.items() if k != "attach_text"}, "hidden": bool(r["hidden"]),
                    "deadline": min(filter(None, (r["deadline"], closes.get(key))), default=None),  # 둘 중 이른 날
                    "profiles": [{"name": n, "hits": h} for n, h in hits if h is not None],
                    "summary": summaries.get(key), "files": files.get(key, []), "has_text": bool(r["attach_text"]),
                    "assessment": judged.get(key)})
    return out


class PastedFile(BaseModel):
    name: str = Field(max_length=300)
    data: str  # base64


class Pasted(BaseModel):
    text: str = Field(default="", max_length=100_000)
    url: str = Field(default="", max_length=2000)
    files: list[PastedFile] = Field(default=[], max_length=5)


@app.post("/api/manual")
def add_manual(body: Pasted):
    """직접 붙여넣은 공고(글·캡처 이미지·PDF·한글)를 바로 판단해서 저장. 판단에 실패하면 아무것도 저장하지 않음."""
    url = body.url.strip()
    if url and not re.match(r"https?://", url, re.I):  # 화면에 링크로 나가므로 javascript: 같은 주소는 막음
        raise HTTPException(400, "공고 주소는 http:// 나 https:// 로 시작해야 해요")
    if sum(len(f.data) for f in body.files) * 3 // 4 > MAX_DOC:
        raise HTTPException(413, "파일은 모두 합쳐 20MB까지예요")
    texts = [body.text.strip()]
    try:
        for f in body.files:
            data = base64.b64decode(f.data, validate=True)
            texts.append(f"=== {f.name} ===\n" + (attach.extract(f.name, data) or summary.read_notice(f.name, data)))
    except binascii.Error:
        raise HTTPException(400, "파일을 읽지 못했어요")
    except ValueError as e:
        raise HTTPException(415, str(e))
    except RuntimeError as e:
        raise HTTPException(502, f"파일을 읽지 못했어요: {e}")
    text = "\n\n".join(t for t in texts if t)
    if len(text) < 30:
        raise HTTPException(400, "공고 내용이 너무 짧아요. 자격 요건이 보이는 부분까지 붙여넣어 주세요")
    db = collect.connect()
    collect.ensure_profile(db)
    filters = collect.load_config()["filter"]
    asked = [q for (q,) in db.execute("SELECT question FROM profile")]
    try:
        info, res = summary.assess_pasted(text, collect.profile(db), asked, collect.interest_names(filters), collect.skill_names(db))
    except RuntimeError as e:
        raise HTTPException(502, f"판단하지 못했어요: {e}")
    return {"id": collect.add_manual(db, info, text, url, res, filters)}


class PrepDoc(BaseModel):
    name: str = Field(max_length=200)
    note: str = Field(default="", max_length=500)
    kind: Literal["작성", "발급"]
    doc: int | None = None  # documents.id
    done: bool = False


class Prep(BaseModel):
    documents: list[PrepDoc] = Field(default=[], max_length=50)
    draft: str = Field(default="", max_length=30_000)


class Track(BaseModel):
    track: str = Field(default="", max_length=200)


def _posting(db, source, job_id):
    row = db.execute("SELECT j.*, d.text FROM jobs j LEFT JOIN details d USING (source, id) WHERE source = ? AND id = ?",
                     (source, job_id)).fetchone()
    if not row:
        raise HTTPException(404, "공고 없음")
    text = collect.posting_text(dict(row))
    if not text:
        raise HTTPException(502, "공고 내용을 불러오지 못했어요")
    return f"기관: {row['company']}\n제목: {row['title']}\n{text}"


def _save_prep(db, source, job_id, **cols):
    db.execute("INSERT OR IGNORE INTO prep (source, id) VALUES (?, ?)", (source, job_id))
    for col, value in {**cols, "updated_at": datetime.now(timezone.utc).isoformat()}.items():
        db.execute(f"UPDATE prep SET {col} = ? WHERE source = ? AND id = ?", (value, source, job_id))  # col 은 코드에 적힌 이름만
    db.commit()


@app.get("/api/jobs/{source}/{job_id}/prep")
def get_prep(source: str, job_id: str):
    row = collect.connect().execute("SELECT * FROM prep WHERE source = ? AND id = ?", (source, job_id)).fetchone()
    return {"track": row["track"] if row else None, "documents": json.loads(row["documents"] or "[]") if row else [],
            "draft": (row["draft"] or "") if row else ""}


@app.put("/api/jobs/{source}/{job_id}/prep")
def put_prep(source: str, job_id: str, body: Prep):
    db = collect.connect()
    if not db.execute("SELECT 1 FROM jobs WHERE source = ? AND id = ?", (source, job_id)).fetchone():
        raise HTTPException(404, "공고 없음")
    _save_prep(db, source, job_id, draft=body.draft,
               documents=json.dumps([d.model_dump() for d in body.documents], ensure_ascii=False))
    return {"ok": True}


@app.post("/api/jobs/{source}/{job_id}/prep/checklist")
def make_checklist(source: str, job_id: str, body: Track):
    """공고의 제출서류를 뽑고, 확인해 저장한 내 서류와 짝지음. 준비했다고 표시한 것은 이름이 같으면 남김."""
    db = collect.connect()
    posting = _posting(db, source, job_id)
    mine = db.execute("SELECT id, note FROM documents WHERE confirmed = 1 AND note != ''").fetchall()
    try:
        docs = summary.checklist(body.track, [m["note"] for m in mine], posting)
    except RuntimeError as e:
        raise HTTPException(502, f"만들지 못했어요: {e}")
    done = {d["name"] for d in get_prep(source, job_id)["documents"] if d["done"]}
    docs = [{**d, "doc": None if d["doc"] is None else mine[d["doc"]]["id"], "done": d["name"] in done} for d in docs]
    _save_prep(db, source, job_id, track=body.track, documents=json.dumps(docs, ensure_ascii=False))
    return {"documents": docs}


@app.post("/api/jobs/{source}/{job_id}/prep/draft")
def make_draft(source: str, job_id: str, body: Track):
    db = collect.connect()
    posting = _posting(db, source, job_id)
    try:
        text = summary.draft(body.track, collect.profile(db), get_experience()["text"], posting)
    except RuntimeError as e:
        raise HTTPException(502, f"만들지 못했어요: {e}")
    _save_prep(db, source, job_id, track=body.track, draft=text)
    return {"draft": text}


class Experience(BaseModel):
    text: str = Field(default="", max_length=20_000)


@app.get("/api/experience")
def get_experience():
    """경험 정리. 자기소개서 초안을 만들 때만 Claude 에 보내고 자격 판단에는 쓰지 않음."""
    row = collect.connect().execute("SELECT value FROM meta WHERE key = 'experience'").fetchone()
    return {"text": row[0] if row else ""}


@app.put("/api/experience")
def put_experience(body: Experience):
    db = collect.connect()
    db.execute("INSERT OR REPLACE INTO meta VALUES ('experience', ?)", (body.text.strip(),))
    db.commit()
    return {"ok": True}


@app.get("/api/profile")
def get_profile():
    """'내 정보': 질문, 답, 그 질문을 물은 진행 중 공고 제목."""
    db = collect.connect()
    collect.ensure_profile(db)
    asked_by = {}
    for title, qs in db.execute("""SELECT j.title, a.questions FROM assessments a JOIN jobs j USING (source, id)
                                   WHERE COALESCE(a.relevant, 1) = 1 AND (j.deadline IS NULL OR j.deadline >= date('now', 'localtime'))"""):
        for q in json.loads(qs or "[]"):
            asked_by.setdefault(q, []).append(title)
    return [{"question": q, "answer": a, "asked_by": asked_by.get(q, [])}
            for q, a in db.execute("SELECT question, answer FROM profile ORDER BY rowid")]


class Answer(BaseModel):
    question: str = Field(min_length=1, max_length=300)
    answer: str = Field(default="", max_length=2000)


@app.put("/api/profile")
def put_profile(body: Answer):
    collect.answer(collect.connect(), body.question, body.answer)
    return {"ok": True}


MAX_DOC = 20_000_000  # PDF 는 base64 로 늘어나도 Claude 한도(32MB) 안
INLINE = {"pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


@app.get("/api/documents")
def documents():
    return [{**dict(r), "confirmed": bool(r["confirmed"])} for r in collect.connect().execute(
        "SELECT id, name, LENGTH(data) AS size, note, confirmed, uploaded_at FROM documents ORDER BY id DESC")]


@app.post("/api/documents")
async def add_document(request: Request, x_file_name: str = Header(max_length=1000)):
    """본문이 파일 그대로. 이름은 실명이 들어갈 수 있어 주소(→ server.log) 대신 헤더로 받음."""
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_DOC:
            raise HTTPException(413, "20MB 이하 파일만 올릴 수 있어요")
    if not data:
        raise HTTPException(400, "빈 파일이에요")
    db = collect.connect()
    cur = db.execute("INSERT INTO documents (name, data, uploaded_at) VALUES (?, ?, ?)",
                     (unquote(x_file_name)[:200], data, datetime.now(timezone.utc).isoformat()))
    db.commit()
    return {"id": cur.lastrowid}


def _document(db, doc_id):
    row = db.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
    if not row:
        raise HTTPException(404, "서류 없음")
    return row


@app.post("/api/documents/{doc_id}/read")
def read_document(doc_id: int):
    """Claude 로 내용을 뽑아 초안으로 저장. 내가 확인해 저장하기 전에는 판단에 쓰지 않음."""
    db = collect.connect()
    doc = _document(db, doc_id)
    try:
        note = summary.read_document(doc["name"], doc["data"])
    except ValueError as e:
        raise HTTPException(415, str(e))
    except RuntimeError as e:
        raise HTTPException(502, f"읽지 못했어요: {e}")
    db.execute("UPDATE documents SET note = ? WHERE id = ? AND confirmed = 0", (note, doc_id))
    db.commit()
    return {"note": note}


class Note(BaseModel):
    note: str = Field(max_length=5000)


@app.put("/api/documents/{doc_id}")
def confirm_document(doc_id: int, body: Note):
    db = collect.connect()
    _document(db, doc_id)
    db.execute("UPDATE documents SET note = ?, confirmed = 1 WHERE id = ?", (body.note.strip(), doc_id))
    collect.rejudge_open(db)
    db.commit()
    return {"ok": True}


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: int):
    db = collect.connect()
    if _document(db, doc_id)["confirmed"]:
        collect.rejudge_open(db)
    db.execute("PRAGMA secure_delete = ON")  # 민감한 서류라 DB 파일 안에도 남기지 않음
    db.execute("DELETE FROM documents WHERE id = ?", (doc_id,))
    db.commit()
    return {"ok": True}


@app.get("/api/documents/{doc_id}/file")
def document_file(doc_id: int):
    doc = _document(collect.connect(), doc_id)
    media = INLINE.get(doc["name"].lower().rsplit(".", 1)[-1])  # 그 밖의 형식(html 등)은 열지 않고 내려받기만
    return Response(doc["data"], media_type=media or "application/octet-stream", headers={
        "Content-Disposition": f"{'inline' if media else 'attachment'}; filename*=UTF-8''{quote(doc['name'])}",
        "X-Content-Type-Options": "nosniff"})


def _job_file(db, source, job_id, name):
    row = db.execute("SELECT path FROM attachments WHERE source = ? AND id = ? AND name = ?",
                     (source, job_id, name)).fetchone()
    if not row or not row["path"] or not (ROOT / row["path"]).is_file():
        raise HTTPException(404, "파일 없음")
    return ROOT / row["path"]  # 경로는 요청값이 아니라 DB 에 저장된 값만 씀


@app.get("/api/jobs/{source}/{job_id}/files/{name:path}")
def job_file(source: str, job_id: str, name: str):
    path = _job_file(collect.connect(), source, job_id, name)
    media = "application/pdf" if path.suffix.lower() == ".pdf" else None  # PDF 는 브라우저에서 바로 열림
    return FileResponse(path, media_type=media, filename=None if media else name,
                        content_disposition_type="inline" if media else "attachment")


@app.get("/api/jobs/{source}/{job_id}/text", response_class=PlainTextResponse)
def job_text(source: str, job_id: str):
    """첨부 본문 글자 (HWP 처럼 브라우저가 못 여는 파일을 바로 읽기용)."""
    row = collect.connect().execute("SELECT text FROM details WHERE source = ? AND id = ?", (source, job_id)).fetchone()
    if not row or not row["text"]:
        raise HTTPException(404, "본문 없음")
    return row["text"]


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
