"""카카오톡 '나에게 보내기'. 최초 1회 `python kakao.py` 로 로그인해서 토큰을 받는다."""
import http.server
import json
import os
import re
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

TOKEN_FILE = Path(__file__).parent / "kakao_token.json"
REDIRECT_URI = "http://localhost:8000/callback"
MAX_SINGLE = 5  # 공고별로 따로 보내는 최대 개수, 나머지는 목록 한 통


def _cut(s, n):
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[:n - 1] + "…"


CHANCE = {"높음": "🟢 높음", "보통": "🟡 보통", "낮음": "🔴 낮음"}


def _feed(title, desc, rows, total, url):
    """표처럼 보이는 피드 템플릿: rows [(항목, 내용)] 최대 5줄, total (항목, 내용)은 맨 아래 굵은 줄. 글자 수는 카톡이 보여주는 한도."""
    link = {"web_url": url, "mobile_web_url": url}
    return {"object_type": "feed", "content": {"title": title, "description": desc, "link": link},
            "item_content": {"items": [{"item": _cut(k, 6), "item_op": _cut(v, 25)} for k, v in rows[:5]],
                             "sum": _cut(total[0], 6), "sum_op": _cut(total[1], 11)},
            "buttons": [{"title": "공고 보기", "link": link}]}


def build_list(jobs):
    """한꺼번에 보내는 나머지 공고: 한 줄에 공고 하나."""
    rows = [(f"가능성 {j['chance']}" if j.get("chance") else j.get("eligibility") or "새 공고", f"{j['company']} {j['title']}") for j in jobs]
    total = ("나머지", f"{len(jobs) - 5}건 더 있음") if len(jobs) > 5 else ("합계", f"{len(jobs)}건")
    return _feed(f"새 공고 {len(jobs)}건 더", "웹의 공고 탭에서 모두 볼 수 있어요", rows, total, jobs[0]["url"])


def build_job(j):
    """공고 한 건: 분야·자격·급여·접수·일정 표와 취업 가능성(없으면 자격 판단)."""
    from attach import snippet
    from collect import ATTACH_MARK
    elig, desc = j.get("eligibility"), j.get("reason") or ""
    chance = j.get("chance")
    if chance and elig == "가능":
        desc = f"✅ 지원 가능 · {j.get('chance_reason') or desc}"
    if elig == "확인 필요":
        desc += " → 웹 '내 정보'에서 답해 주세요"
    hits = j.get("hits") or []
    if not desc and hits and all(h.endswith(ATTACH_MARK) for h in hits):
        kw = max((h[:-len(ATTACH_MARK)] for h in hits), key=len)  # 긴 키워드가 대개 더 구체적
        body = re.sub(r"^=== .* ===$", "", j.get("attach_text") or "", flags=re.M)  # 파일명 줄 말고 본문에서
        desc = f"[첨부에서 발견] …{snippet(body, kw, 25)}…"
    rows = list((j.get("brief") or {}).items())
    if not rows:  # 짧은 내용이 없으면 요약 줄을 잘라 씀
        rows = [(k, v.strip()) for k, sep, v in (l.partition(":") for l in (j.get("summary") or "").splitlines()) if sep]
    if not rows:  # 판단 전 공고
        rows = [("지역", j.get("location") or "공고 참고"), ("마감", j.get("deadline") or "상시")]
    mark = {"가능": "✅ 지원 가능", "미달": "⛔ 자격 미달", "확인 필요": "❓ 확인 필요"}.get(elig, "판단 전")
    total = ("가능성", CHANCE[chance] + ("·확인 필요" if elig == "확인 필요" else "")) if chance else ("판단", mark)
    return _feed(f"{j['company']} | {j['title']}", desc, rows, total, j["url"])


def send_jobs(jobs):
    """보낸 공고 목록을 돌려줌. 하나도 못 보내면 예외, 중간에 실패하면 거기까지 보낸 것만 돌려줌."""
    msgs = [(build_job(j), [j]) for j in jobs[:MAX_SINGLE]]
    if jobs[MAX_SINGLE:]:
        rest = jobs[MAX_SINGLE:]
        msgs.append((build_list(rest), rest))
    if not (os.environ.get("KAKAO_REST_API_KEY") and TOKEN_FILE.exists()):
        print("[카카오 미설정 → 콘솔 출력]\n" + "\n".join(json.dumps(m[0], ensure_ascii=False) for m in msgs))
        return jobs
    sent = []
    for template, js in msgs:
        try:
            res = _post("https://kapi.kakao.com/v2/api/talk/memo/default/send",
                        {"template_object": json.dumps(template, ensure_ascii=False)},
                        {"Authorization": f"Bearer {_access_token()}"})
            if res.get("result_code") != 0:
                raise RuntimeError(f"카카오 전송 실패: {res}")
        except RuntimeError as e:
            if not sent:
                raise
            print(f"[카카오] {e} → 나머지는 다음 실행 때")
            break
        sent += js
    return sent


def _access_token():
    tok = json.loads(TOKEN_FILE.read_text())
    if time.time() < tok["expires_at"] - 60:
        return tok["access_token"]
    new = _post("https://kauth.kakao.com/oauth/token", _with_secret({
        "grant_type": "refresh_token",
        "client_id": os.environ["KAKAO_REST_API_KEY"],
        "refresh_token": tok["refresh_token"],
    }))
    _save({**tok, **new})  # refresh_token 은 만료가 가까울 때만 새로 내려옴
    return new["access_token"]


def _save(tok):
    if "expires_in" in tok:
        tok["expires_at"] = time.time() + tok.pop("expires_in")
    TOKEN_FILE.write_text(json.dumps(tok))


def _with_secret(data):
    if os.environ.get("KAKAO_CLIENT_SECRET"):
        data["client_secret"] = os.environ["KAKAO_CLIENT_SECRET"]
    return data


def _post(url, data, headers=None):
    req = urllib.request.Request(url, urllib.parse.urlencode(data).encode(), headers or {})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"카카오 API 오류 {e.code}: {e.read().decode(errors='replace')}") from None


def login():
    key = os.environ["KAKAO_REST_API_KEY"]
    got = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            got.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("로그인 완료. 이 창은 닫아도 됩니다.".encode())

        def log_message(self, *a):
            pass

    webbrowser.open("https://kauth.kakao.com/oauth/authorize?" + urllib.parse.urlencode({
        "client_id": key, "redirect_uri": REDIRECT_URI, "response_type": "code", "scope": "talk_message"}))
    with http.server.HTTPServer(("localhost", 8000), Handler) as srv:
        while "code" not in got and "error" not in got:
            srv.handle_request()
    if "error" in got:
        raise SystemExit(f"로그인 실패: {got}")
    _save(_post("https://kauth.kakao.com/oauth/token", _with_secret({
        "grant_type": "authorization_code", "client_id": key,
        "redirect_uri": REDIRECT_URI, "code": got["code"]})))
    print(f"토큰 저장: {TOKEN_FILE}")


if __name__ == "__main__":
    from collect import load_env
    load_env()
    login()
