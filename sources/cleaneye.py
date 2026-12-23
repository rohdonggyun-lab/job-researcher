"""클린아이: 한국지역정보개발원_채용정보 조회 서비스, 지방공기업·출자출연기관 (https://www.data.go.kr/data/15159757/openapi.do)"""
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from .alio import _experience, _ymd

API = "https://apis.data.go.kr/B551982/openApiEmployInfo/openXmlEmployInfo"
# 시도코드: 007001 서울 ~ 007017 세종. 005 는 옛 광주(전남광주로 통합돼 비어 있음)
REGIONS = [f"0070{n:02d}" for n in range(1, 18) if n != 5]
SIDO = {"충청북도": "충북", "충청남도": "충남", "전북특별자치도": "전북", "경상북도": "경북", "경상남도": "경남",
        "전남광주통합특별시": "전남광주"}


def fetch(cfg):
    key = os.environ.get("DATA_GO_KR_SERVICE_KEY")
    if not key:
        raise RuntimeError("DATA_GO_KR_SERVICE_KEY 가 .env 에 없습니다")
    jobs, failed = [], []
    for code in REGIONS:  # 진행 중·예정 공고만 옴 (하루 한도 10,000건)
        qs = urllib.parse.urlencode({"serviceKey": key, "sidoCd": code, "type": "xml"})
        try:
            with urllib.request.urlopen(f"{API}?{qs}", timeout=30) as r:
                jobs += parse(ET.fromstring(r.read()))
        except urllib.error.HTTPError:  # 키 미등록·한도 초과 등은 모든 지역이 같음
            raise
        except (OSError, ET.ParseError, RuntimeError) as e:  # 한 지역이 실패해도 나머지는 계속
            failed.append(f"{code}: {e}")
    if failed:
        print(f"[클린아이] 지역 실패 {failed}", file=sys.stderr)
    if len(failed) == len(REGIONS):
        raise RuntimeError(f"클린아이 API 오류: {failed[0]}")
    return jobs


def parse(root):
    msg = root.findtext(".//resultMsg") or ""
    if msg != "SUCCESS_INFO" and "NOTEXISTDATA" not in msg:
        raise RuntimeError(msg or "알 수 없는 응답")
    out = []
    for it in root.iter("item"):
        g = lambda tag: v if (v := (it.findtext(tag) or "").strip()) not in ("-", "null") else ""
        if "합격자" in g("ENT_TITLE"):  # 합격자 발표 공지는 채용공고가 아님
            continue
        sido = g("SIDO_CD")
        out.append({
            "source": "cleaneye",
            "id": g("NO"),
            "company": g("ENT_NAME"),
            "title": g("ENT_TITLE"),
            "location": SIDO.get(sido, sido[:2]),
            "keywords": " ".join(filter(None, [g("ENT_RECRUIT"), g("JOB_TYPE")])),
            **_experience(g("EMPLOY_GB")),
            "url": f"https://job.cleaneye.go.kr/user/ypCareersData.do?idx={g('NO')}",
            "posted_at": _ymd(g("PUB_DATE")),
            "deadline": _ymd(g("PUB_END_DATE")),
        })
    return out
