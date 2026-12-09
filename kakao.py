"""카카오톡 '나에게 보내기'. 최초 1회 `python kakao.py` 로 로그인해서 토큰을 받는다."""
import http.server
import json
import os
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

TOKEN_FILE = Path(__file__).parent / "kakao_token.json"
REDIRECT_URI = "http://localhost:8000/callback"
TEXT_LIMIT = 200  # 카카오 텍스트 템플릿 최대 길이


def build_text(jobs):
    lines = [f"새 공고 {len(jobs)}건"]
    for j in jobs:
        line = f"· {j['company']} | {j['title']}"
        if len("\n".join(lines + [line])) > TEXT_LIMIT - 10:
            lines.append(f"…외 {len(jobs) - (len(lines) - 1)}건")
            break
        lines.append(line)
    return "\n".join(lines)[:TEXT_LIMIT]


def send_jobs(jobs):
    text = build_text(jobs)
    if not (os.environ.get("KAKAO_REST_API_KEY") and TOKEN_FILE.exists()):
        print("[카카오 미설정 → 콘솔 출력]\n" + text)
        return
    # shortcut: 텍스트 템플릿이라 링크는 첫 공고 하나뿐, 실제 키로 확인 후 리스트 템플릿으로 바꿀 것
    link = {"web_url": jobs[0]["url"], "mobile_web_url": jobs[0]["url"]}
    template = {"object_type": "text", "text": text, "link": link, "button_title": "첫 공고 보기"}
    res = _post("https://kapi.kakao.com/v2/api/talk/memo/default/send",
                {"template_object": json.dumps(template, ensure_ascii=False)},
                {"Authorization": f"Bearer {_access_token()}"})
    if res.get("result_code") != 0:
        raise RuntimeError(f"카카오 전송 실패: {res}")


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
