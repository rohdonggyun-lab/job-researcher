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
TEXT_LIMIT = 200  # 카카오 텍스트 템플릿 최대 길이


MAX_SINGLE = 5  # 공고별로 따로 보내는 최대 개수, 나머지는 목록 한 통


def build_text(jobs):
    lines = [f"새 공고 {len(jobs)}건"]
    for j in jobs:
        line = f"· {j['company']} | {j['title']}"
        if len("\n".join(lines + [line])) > TEXT_LIMIT - 10:
            lines.append(f"…외 {len(jobs) - (len(lines) - 1)}건")
            break
        lines.append(line)
    return "\n".join(lines)[:TEXT_LIMIT]


def build_job_text(j):
    """공고 한 건: 제목, (첨부에서만 걸렸으면 그 문장), 요약. 넘치는 줄은 뺌."""
    from attach import snippet
    from collect import ATTACH_MARK
    lines = [f"{j['company']} | {j['title']}"[:70]]
    hits = j.get("hits") or []
    if hits and all(h.endswith(ATTACH_MARK) for h in hits):
        kw = max((h[:-len(ATTACH_MARK)] for h in hits), key=len)  # 긴 키워드가 대개 더 구체적
        body = re.sub(r"^=== .* ===$", "", j.get("attach_text") or "", flags=re.M)  # 파일명 줄 말고 본문에서
        lines.append(f"[첨부에서 발견] …{snippet(body, kw, 25)}…")
    elig, reason = j.get("eligibility"), j.get("reason") or ""
    if elig == "가능":
        lines.append(f"✅ 지원 가능 {reason}".strip())
    elif elig == "미달":
        lines.append(f"⛔ 자격 미달: {reason}")
    elif elig == "확인 필요":
        lines.append(f"❓ 확인 필요: {reason} → 웹 '내 정보'에서 답해 주세요")
    lines += (j.get("summary") or "").splitlines()
    text = ""
    for line in lines:
        if len(text) + len(line) + 1 > TEXT_LIMIT:
            break
        text += ("\n" if text else "") + line
    return text


def send_jobs(jobs):
    """보낸 공고 목록을 돌려줌. 하나도 못 보내면 예외, 중간에 실패하면 거기까지 보낸 것만 돌려줌."""
    msgs = [(build_job_text(j), j["url"], [j]) for j in jobs[:MAX_SINGLE]]
    if jobs[MAX_SINGLE:]:
        rest = jobs[MAX_SINGLE:]
        msgs.append((build_text(rest), rest[0]["url"], rest))
    if not (os.environ.get("KAKAO_REST_API_KEY") and TOKEN_FILE.exists()):
        print("[카카오 미설정 → 콘솔 출력]\n" + "\n\n".join(m[0] for m in msgs))
        return jobs
    sent = []
    for text, url, js in msgs:
        link = {"web_url": url, "mobile_web_url": url}
        template = {"object_type": "text", "text": text, "link": link, "button_title": "공고 보기"}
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
