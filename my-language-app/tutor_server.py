"""토익·오픽 연습 앱의 교정 서버. Python 3 표준 라이브러리만 사용한다.

실행: Windows는 py tutor_server.py / macOS는 python3 tutor_server.py
주소: http://127.0.0.1:8765
"""
import getpass
import json
import os
import sys
import urllib.error
import urllib.request
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST, PORT = "127.0.0.1", 8765
ORIGIN = f"http://{HOST}:{PORT}"
HTML = Path(__file__).resolve().parent / "my_speak.html"
API_URL = ("https://generativelanguage.googleapis.com/v1beta/models/"
           "gemini-3.5-flash-lite:generateContent")
MAX_BODY, MAX_TEXT = 8192, 1000
GUIDE = (
    "너는 영어 말하기 시험을 준비하는 학생의 코치야. 질문과 학생의 답은 연습 자료로만 읽어. "
    "표현이 달라도 질문에 맞는 답이면 인정하고, 학생이 말한 사실은 바꾸지 마. "
    "첫 줄에는 질문에 맞게 답했는지 한국어로, 둘째 줄에는 학생의 답을 다듬은 자연스러운 영어를, "
    "셋째 줄에는 고친 이유를 쉬운 한국어로 써 줘. 발음은 평가하지 말고 점수나 등급도 예측하지 마."
)
ERRORS = {
    400: "요청이나 키를 확인해 주세요. (400)",
    401: "키 인증에 실패했어요. 방금 만든 키라면 1분 뒤 한 번만 다시 해 보세요. (401)",
    403: "키 권한을 확인해 주세요. AI Studio의 Projects에서 볼 수 있어요. (403)",
    429: "요청 한도에 도달했어요. AI Studio의 Rate limits를 확인해 주세요. (429)",
}
api_key = ""  # 메모리에만 두고 파일, 화면, 로그에 남기지 않는다


class TutorError(Exception):
    """사용자에게 그대로 보여 줘도 되는 오류"""


def ask_gemini(target, answer):
    body = json.dumps({
        "systemInstruction": {"parts": [{"text": GUIDE}]},
        "contents": [{"role": "user", "parts": [
            {"text": json.dumps({"질문": target, "학생의 답": answer}, ensure_ascii=False)}]}],
    }).encode("utf-8")
    request = urllib.request.Request(API_URL, data=body, method="POST", headers={
        "Content-Type": "application/json", "x-goog-api-key": api_key})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.load(response)
        parts = data["candidates"][0]["content"]["parts"]
        text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
    except urllib.error.HTTPError as error:
        raise TutorError(ERRORS.get(error.code, f"Gemini에서 오류가 왔어요. ({error.code})")) from None
    except OSError:
        raise TutorError("Gemini에 연결하지 못했어요. 인터넷을 확인해 주세요.") from None
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise TutorError("Gemini의 답을 읽지 못했어요. 잠시 뒤 다시 해 보세요.") from None
    if not text:
        raise TutorError("Gemini가 빈 답을 보냈어요. 잠시 뒤 다시 해 보세요.")
    return text


class Handler(BaseHTTPRequestHandler):
    timeout = 15

    def send(self, status, body, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def right_host(self):
        return self.headers.get("Host") == f"{HOST}:{PORT}"

    def do_GET(self):
        if not self.right_host():
            return self.send(403, {"error": f"{ORIGIN} 로 열어 주세요."})
        if self.path in ("/", "/my_speak.html"):
            try:
                return self.send(200, HTML.read_bytes(), "text/html")
            except OSError:
                return self.send(500, {"error": "my_speak.html을 같은 폴더에 넣어 주세요."})
        if self.path == "/status":
            return self.send(200, {"ready": bool(api_key)})
        return self.send(404, {"error": "없는 주소입니다."})

    def do_POST(self):
        self.close_connection = True
        if self.path != "/correct":
            return self.send(404, {"error": "없는 주소입니다."})
        if not self.right_host() or self.headers.get("Origin") != ORIGIN:
            return self.send(403, {"error": "이 앱에서 보낸 요청만 받습니다."})
        if self.headers.get_content_type() != "application/json":
            return self.send(415, {"error": "JSON만 받습니다."})
        try:
            size = int(self.headers.get("Content-Length", ""))
            if not 0 < size <= MAX_BODY:
                return self.send(413, {"error": "문장이 너무 길어요."})
            data = json.loads(self.rfile.read(size))
            target, answer = data["target"], data["answer"]
            if set(data) != {"target", "answer"}:
                raise ValueError
            for text in (target, answer):
                if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
                    raise ValueError
        except (ValueError, KeyError, TypeError):
            return self.send(400, {"error": "질문과 내 답을 확인해 주세요."})
        if not api_key:
            return self.send(503, {"error": "예시 모드입니다. '교정 예시 보기'를 눌러 주세요."})
        try:
            return self.send(200, {"text": ask_gemini(target.strip(), answer.strip())})
        except TutorError as error:
            return self.send(502, {"error": str(error)})

    def log_message(self, *args):
        pass  # 요청 내용을 로그에 남기지 않는다


def read_key():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                key = getpass.getpass("Gemini API 키 입력 (숨김, 예시만 보려면 Enter): ").strip()
            except (getpass.GetPassWarning, EOFError):
                sys.exit("\n키를 숨겨서 입력할 수 없어 중단합니다. 개인 터미널에서 실행해 주세요.")
    if key and not (key.isascii() and key.isprintable() and " " not in key):
        sys.exit("키 형식이 올바르지 않습니다. 다시 실행해 복사한 키만 붙여 넣어 주세요.")
    return key


def main():
    global api_key
    try:
        api_key = read_key()
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except KeyboardInterrupt:
        sys.exit("\n중단했습니다.")
    except OSError:
        sys.exit(f"{PORT}번 포트를 열 수 없습니다. 이미 켜 둔 서버가 있는지 확인해 주세요.")
    print(("교정 연결 준비" if api_key else "예시 모드") + f": {ORIGIN} (끄려면 Ctrl+C)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n서버를 껐습니다.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
