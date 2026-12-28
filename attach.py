"""나라일터·잡알리오·클린아이 공고의 첨부파일(PDF/HWP/HWPX) 내려받기와 본문 글자 추출."""
import html
import http.cookiejar
import io
import re
import struct
import time
import urllib.parse
import urllib.request
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).parent
FILES_DIR = ROOT / "attachments"  # 조건에 맞는 공고의 원본만 보관 (git 제외)
MAX_BYTES = 20_000_000
MAX_TEXT = 60_000  # 파일 하나당 저장할 글자 수 상한
UA = "Mozilla/5.0 (job-researcher; personal use)"


def download(job):
    """공고 페이지의 첨부파일을 [(파일명, bytes)] 로. 지원하지 않는 출처는 []."""
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.addheaders = [("User-Agent", UA)]
    page = op.open(job["url"], timeout=20).read().decode("utf-8", "replace")
    out = []
    for name, req in _links(job, page):
        time.sleep(0.3)  # 기관 서버에 부담 주지 않게
        with op.open(req, timeout=30) as r:
            data = r.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES or data[:15].lstrip().lower().startswith((b"<!doctype", b"<html")):
            continue  # 너무 크거나, 파일 대신 오류 페이지
        out.append((name, data))
    return out


def page_text(job, limit=10_000):
    """공고 페이지 본문 글자 (잡알리오는 응시자격·우대사항이 첨부가 아니라 페이지에 있음)."""
    req = urllib.request.Request(job["url"], headers={"User-Agent": UA})
    page = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace")
    page = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    lines = (" ".join(l.split()) for l in html.unescape(re.sub(r"<[^>]+>", "\n", page)).splitlines())
    text = "\n".join(l for l in lines if l)
    start = max(0, text.find(job["title"][:15]))  # 메뉴 글자 건너뛰고 공고 제목부터
    return text[start:start + limit]


def _links(job, page):
    if job["source"] == "narailter":  # gfn_fileDown('이름','uuid','저장구분') → downFile.do POST (세션 쿠키 필요)
        for name, uuid, gbn in re.findall(r"gfn_fileDown\('([^']*)','([^']*)','([^']*)'\)", page):
            data = urllib.parse.urlencode({"filenm": name, "uuid": uuid, "saveGbn": gbn, "empmnsn": job["id"]})
            yield html.unescape(name), urllib.request.Request(
                "https://www.gojobs.go.kr/downFile.do", data.encode(), {"Referer": job["url"]})
    elif job["source"] == "alio":
        for href, label in re.findall(r'href="(https://www\.alio\.go\.kr/download/download\.json\?fileNo=\d+)"[^>]*>(.*?)</a>', page, re.S):
            yield html.unescape(re.sub(r"<[^>]+>", "", label)).strip(), href
    elif job["source"] == "cleaneye":  # fn_FileDown('저장이름','원래이름','경로','화면이름') → FileDownload.do POST
        for stored, name, path in re.findall(r"fn_FileDown\('([^']*)','([^']*)','([^']*)'", page):
            if re.search("지원서|서식|양식|동의서", name) and "공고" not in name:
                continue  # 10분쯤에 파일 15개 정도만 허용(넘으면 429)이라 공고문만 받음
            data = urllib.parse.urlencode({"UPLOAD_FILENAME": html.unescape(stored), "ORIGINAL_FILENAME": html.unescape(name),
                                           "FILE_PATH": html.unescape(path)})
            yield html.unescape(name), urllib.request.Request(
                "https://job.cleaneye.go.kr/file/FileDownload.do", data.encode(), {"Referer": job["url"]})


def extract(name, data):
    """파일 본문 글자. 읽을 수 없는 형식·스캔 PDF 는 ''."""
    ext = name.lower().rsplit(".", 1)[-1]
    try:
        if ext == "pdf":
            from pypdf import PdfReader
            text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)
        elif ext == "hwpx":
            text = _hwpx(data)
        elif ext == "hwp":
            text = _hwp(data)
        else:
            return ""
    except Exception:  # 깨진 파일 하나 때문에 수집 전체가 멈추면 안 됨
        return ""
    return re.sub(r"[ \t]+", " ", text).strip()[:MAX_TEXT]


def unread(text):
    """저장된 본문(=== 파일이름 === 아래에 내용)에서 글자를 못 읽은 이미지·스캔 PDF 이름. 지원서 양식은 뺌."""
    parts = re.split(r"^=== (.+) ===$", text or "", flags=re.M)
    return [n for n, body in zip(parts[1::2], parts[2::2]) if not body.strip()
            and re.search(r"\.(jpe?g|png|webp|gif|pdf)$", n, re.I)
            and ("공고" in n or not re.search("지원서|서식|양식|동의서", n))]


def _hwpx(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    paras = []
    for n in sorted(n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n)):
        for p in re.findall(r"<hp:p[ >].*?</hp:p>", z.read(n).decode("utf-8"), re.S):
            paras.append(html.unescape(re.sub(r"<[^>]+>", "", "".join(re.findall(r"<hp:t[^>]*>(.*?)</hp:t>", p, re.S)))))
    return "\n".join(paras)


PARA_TEXT = 67  # HWPTAG_BEGIN(16) + 51
WIDE_CTRL = set(range(1, 10)) | {11, 12} | set(range(14, 24))  # 8 글자(16바이트)를 차지하는 제어문자


def _hwp(data):
    """HWP 5.0: BodyText/SectionN 스트림의 문단 글자 레코드만 읽음 (배포용·암호 문서는 '')."""
    import olefile
    ole = olefile.OleFileIO(io.BytesIO(data))
    flags = struct.unpack_from("<I", ole.openstream("FileHeader").read(), 36)[0]
    if flags & 0b110:  # 암호 또는 배포용
        return ""
    sections = sorted((s for s in ole.listdir() if s[0] == "BodyText"), key=lambda s: int(s[1][7:]))
    out = []
    for s in sections:
        raw = ole.openstream(s).read()
        buf = zlib.decompress(raw, -15) if flags & 1 else raw
        i = 0
        while i + 4 <= len(buf):
            h = struct.unpack_from("<I", buf, i)[0]
            tag, size, i = h & 0x3FF, h >> 20, i + 4
            if size == 0xFFF:
                size, i = struct.unpack_from("<I", buf, i)[0], i + 4
            if tag == PARA_TEXT:
                out.append(_para(buf[i:i + size]))
            i += size
    return "\n".join(out)


def _para(b):
    kept, j = bytearray(), 0  # UTF-16 코드 단위를 모아 한 번에 디코딩 (한자 등 서로게이트 쌍 보존)
    while j + 2 <= len(b):
        c = struct.unpack_from("<H", b, j)[0]
        if c in WIDE_CTRL:
            kept += b"\t\x00" if c == 9 else b""
            j += 16
            continue
        if c >= 32:
            kept += b[j:j + 2]
        elif c in (10, 13):
            kept += b"\n\x00"
        j += 2
    return kept.decode("utf-16-le", "replace")


def snippet(text, kw, width=40):
    """본문에서 키워드가 처음 나온 곳 앞뒤 글자 (왜 걸렸는지 보여주기용)."""
    i = text.lower().find(kw.lower())
    if i < 0:
        return ""
    s = text[max(0, i - width):i + len(kw) + width]
    return " ".join(s.split())


def save(job, name, data):
    d = FILES_DIR / job["source"] / re.sub(r"\W", "_", job["id"])
    d.mkdir(parents=True, exist_ok=True)
    p = d / re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name)[:150]
    p.write_bytes(data)
    return str(p.relative_to(ROOT))
