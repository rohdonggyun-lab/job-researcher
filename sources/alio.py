"""잡알리오: 재정경제부_공공기관 채용정보 조회서비스 (https://www.data.go.kr/data/15125273/openapi.do)"""
import json
import os
import urllib.parse
import urllib.request
from datetime import date, timedelta

API = "https://apis.data.go.kr/1051000/recruitment/list"
LOOKBACK_DAYS = 7  # 최근 7일 안에 공시된 진행 중 공고만 조회 (일일 호출 한도 1000건)
MAX_PAGES = 10


def fetch(cfg):
    key = os.environ.get("DATA_GO_KR_SERVICE_KEY")
    if not key:
        raise RuntimeError("DATA_GO_KR_SERVICE_KEY 가 .env 에 없습니다")
    today = date.today()
    jobs = []
    for page in range(1, MAX_PAGES + 1):
        qs = urllib.parse.urlencode({
            "serviceKey": key, "resultType": "json", "numOfRows": 100, "pageNo": page,
            "ongoingYn": "Y",
            # pbancEndYmd 는 공시일 범위가 아니라 마감일 조건이라 넣지 않음
            "pbancBgngYmd": (today - timedelta(days=LOOKBACK_DAYS)).isoformat(),
        })
        with urllib.request.urlopen(f"{API}?{qs}", timeout=20) as r:
            body = r.read().decode("utf-8")
        if body.lstrip().startswith("<"):  # 키 미등록 등은 XML 오류로 옴
            raise RuntimeError(f"잡알리오 API 오류: {body[:200]}")
        data = json.loads(body)
        if str(data.get("resultCode")) not in ("200", "0"):
            raise RuntimeError(f"잡알리오 API 오류 {data.get('resultCode')}: {data.get('resultMsg')}")
        items = parse(data)
        jobs += items
        if len(items) < 100 or len(jobs) >= int(data.get("totalCount") or 0):
            break
    return jobs


def parse(data):
    out = []
    for it in data.get("result") or []:
        sn = it["recrutPblntSn"]
        out.append({
            "source": "alio",
            "id": str(sn),
            "company": it.get("instNm", ""),
            "title": it.get("recrutPbancTtl", ""),
            "location": it.get("workRgnNmLst") or "",
            "keywords": " ".join(filter(None, [it.get("ncsCdNmLst"), it.get("hireTypeNmLst")])),
            **_experience(it.get("recrutSeNm") or ""),
            # srcUrl 은 기관마다 도메인이 달라 카톡 링크가 막힘 → 잡알리오 공고 페이지로 통일
            "url": f"https://job.alio.go.kr/recruitview.do?idx={sn}",
            "posted_at": _ymd(it.get("pbancBgngYmd")),
            "deadline": _ymd(it.get("pbancEndYmd")),
        })
    return out


def _experience(se):
    # 채용구분 이름(신입/경력/신입+경력 …)만 있고 연차 정보는 없음
    # shortcut: '경력'만이면 최소 1년으로 간주, 실제 recrutSeNm 값을 보고 다듬을 것
    new, career = "신입" in se, "경력" in se
    if new and not career:
        return {"exp_min": 0, "exp_max": 0}
    if career and not new:
        return {"exp_min": 1, "exp_max": None}
    return {"exp_min": None, "exp_max": None}


def _ymd(v):
    d = "".join(c for c in str(v or "") if c.isdigit())
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) >= 8 else None
