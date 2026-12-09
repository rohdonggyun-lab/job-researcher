"""사람인 채용공고 API (https://oapi.saramin.co.kr/guide/job-search)"""
import html
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API = "https://oapi.saramin.co.kr/job-search"


def fetch(cfg):
    key = os.environ.get("SARAMIN_ACCESS_KEY")
    if not key:
        raise RuntimeError("SARAMIN_ACCESS_KEY 가 .env 에 없습니다")
    jobs = []
    for kw in cfg.get("saramin", {}).get("keywords", []):
        qs = urllib.parse.urlencode({"access-key": key, "keywords": kw, "count": 110, "sort": "pd"})
        req = urllib.request.Request(f"{API}?{qs}", headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.load(r)
        if "code" in data:  # 오류 응답: 1 키 없음, 2 잘못된 키, 3 파라미터, 4 일일 한도 초과
            raise RuntimeError(f"사람인 API 오류 code={data['code']}: {data.get('message')}")
        jobs += parse(data)
    return jobs


def parse(data):
    out = []
    for j in data.get("jobs", {}).get("job", []):
        pos = j["position"]
        exp = pos.get("experience-level", {})
        out.append({
            "source": "saramin",
            "id": str(j["id"]),
            "company": html.unescape(j["company"]["detail"]["name"]),
            "title": html.unescape(pos["title"]),
            "location": html.unescape(pos.get("location", {}).get("name", "")),
            "keywords": html.unescape(j.get("keyword", "")),
            **_experience(exp),
            "url": j["url"],
            "posted_at": _ts(j.get("posting-timestamp")),
            "deadline": _ts(j.get("expiration-timestamp")),
        })
    return out


def _experience(exp):
    # code: 1 신입, 2 경력, 3 신입/경력, 0 경력무관. min/max 는 연차
    # shortcut: max=0 을 '상한 없음'으로 해석함, 실제 응답에서 다르면 고칠 것
    code, lo, hi = int(exp.get("code", 0)), exp.get("min") or 0, exp.get("max") or 0
    if code == 0:
        return {"exp_min": None, "exp_max": None}
    if code == 1:
        return {"exp_min": 0, "exp_max": 0}
    return {"exp_min": 0 if code == 3 else lo, "exp_max": hi or None}


def _ts(v):
    return datetime.fromtimestamp(int(v), timezone.utc).isoformat() if v else None
