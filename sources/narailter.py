"""나라일터: 인사혁신처_공공취업정보 조회 서비스 (https://www.data.go.kr/data/15156780/openapi.do)"""
import os
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, timedelta

API = "https://apis.data.go.kr/1760000/PblJobService/getList"
LOOKBACK_DAYS = 7  # 최근 7일 등록 공고 (주 600건 안팎이라 한 번 호출로 충분)

TYPES = {"e01": "공개경쟁채용", "e02": "경력경쟁채용", "e03": "계약직", "e04": "행정지원인력", "e06": "공모직위"}
INSTT = {"g01": "국가공무원", "g02": "지방공무원", "g03": "공공기관", "g04": "교육청"}
# areacode 앞 두 자리(시도) → 이름. 00000 은 전국
SIDO = {"00": "전국", "11": "서울", "26": "부산", "27": "대구", "28": "인천", "29": "광주", "30": "대전",
        "31": "울산", "36": "세종", "41": "경기", "42": "강원", "51": "강원", "43": "충북", "44": "충남",
        "45": "전북", "52": "전북", "46": "전남", "12": "전남광주", "47": "경북", "48": "경남", "50": "제주"}


def fetch(cfg):
    key = os.environ.get("DATA_GO_KR_SERVICE_KEY")
    if not key:
        raise RuntimeError("DATA_GO_KR_SERVICE_KEY 가 .env 에 없습니다")
    today = date.today()
    qs = urllib.parse.urlencode({
        "serviceKey": key, "pageNo": 1, "numOfRows": 1000,
        "Pblanc_ty": "", "Instt_se": "", "Sort_order": "2",  # 필수지만 빈 값 = 전체
        "Begin_de": (today - timedelta(days=LOOKBACK_DAYS)).isoformat(), "End_de": today.isoformat(),
    })
    with urllib.request.urlopen(f"{API}?{qs}", timeout=30) as r:
        root = ET.fromstring(r.read())
    if root.findtext("header/resultCode") != "00":
        raise RuntimeError(f"나라일터 API 오류: {ET.tostring(root, encoding='unicode')[:200]}")
    return parse(root)


def parse(root):
    out = []
    for it in root.iter("item"):
        g = lambda tag: (it.findtext(tag) or "").strip()
        if "합격자" in g("title"):  # 합격자 발표 공지는 채용공고가 아님
            continue
        out.append({
            "source": "narailter",
            "id": g("idx"),
            "company": g("insttname"),
            "title": g("title"),
            "location": ",".join(dict.fromkeys(filter(None, (SIDO.get(c.strip()[:2]) for c in g("areacode").split(","))))),
            "keywords": " ".join(filter(None, [TYPES.get(g("type01")), INSTT.get(g("type02"))])),
            "exp_min": None, "exp_max": None,  # 연차 정보 없음
            "url": f"https://www.gojobs.go.kr/apmView.do?empmnsn={g('idx')}",
            "posted_at": _ymd(g("regdate")),
            "deadline": _ymd(g("enddate")),
        })
    return out


def _ymd(v):
    return f"{v[:4]}-{v[4:6]}-{v[6:8]}" if len(v) == 8 and v.isdigit() else None
