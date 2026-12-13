import re
import asyncio
import io
import json
import os
import ssl
import urllib.parse
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import edge_tts
from gmail_reader import fetch_unread_emails

HOST = "0.0.0.0"
PORT = 8444
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")


def load_config() -> dict:
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_config(data: dict):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


async def synthesize_mp3(text: str, voice: str, rate: str) -> bytes:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    buf = io.BytesIO()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            buf.write(chunk["data"])
    return buf.getvalue()



from gtts import gTTS

def _detect_gtts_lang(text: str, voice: str = "") -> str:
    v = (voice or "").lower()
    if v.startswith("ja") or re.search(r"[\u3040-\u30ff]", text):
        return "ja"
    if v.startswith("ko") or re.search(r"[\uac00-\ud7af]", text):
        return "ko"
    if v.startswith("en") or (re.search(r"[a-zA-Z]{2,}", text) and not re.search(r"[\u4e00-\u9fff]", text)):
        return "en"
    if "hk" in v or "yue" in v:
        return "zh-TW"
    return "zh-TW"

def _pick_edge_voice(text: str, voice: str = "", tone: str = "natural") -> str:
    v = (voice or "").replace("edge::", "").strip()
    t = (tone or "natural").strip().lower()
    lang = _detect_gtts_lang(text, v)

    table = {
        "en": {
            "natural": "en-US-JennyNeural",
            "bright": "en-US-AriaNeural",
            "calm": "en-US-GuyNeural",
            "uk_au": "en-GB-SoniaNeural",
        },
        "ja": {
            "natural": "ja-JP-NanamiNeural",
            "bright": "ja-JP-AoiNeural",
            "calm": "ja-JP-KeitaNeural",
            "uk_au": "ja-JP-DaichiNeural",
        },
        "ko": {
            "natural": "ko-KR-SunHiNeural",
            "bright": "ko-KR-JiMinNeural",
            "calm": "ko-KR-InJoonNeural",
            "uk_au": "ko-KR-BongJinNeural",
        },
    }
    if lang in table:
        return table[lang].get(t, table[lang]["natural"])
    if v and "Neural" in v:
        return v
    return "zh-TW-HsiaoChenNeural"

def synthesize_edge_tts_mp3(text: str, voice: str = "", tone: str = "natural", rate: str = "+0%") -> bytes:
    import asyncio, edge_tts
    edge_voice = _pick_edge_voice(text, voice, tone)
    print(f"[TTS] edge-tts voice={edge_voice} tone={tone} rate={rate}")
    r = (rate or "+0%").strip()
    if not (r.startswith("+") or r.startswith("-")) or not r.endswith("%"):
        r = "+0%"

    async def _run() -> bytes:
        pitch = "-2Hz" if (edge_voice == "zh-TW-HsiaoChenNeural" and (tone or "natural").strip().lower() == "natural") else "+0Hz"
        eff_r = "+4%" if (pitch == "-2Hz" and r == "+0%") else r
        comm = edge_tts.Communicate(text, edge_voice, rate=eff_r, pitch=pitch)
        chunks = []
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])
        return b"".join(chunks)

    return asyncio.run(_run())

def synthesize_tts_mp3(text: str, voice: str = "", tone: str = "natural", rate: str = "+0%") -> bytes:
    try:
        data = synthesize_edge_tts_mp3(text, voice, tone, rate)
        if data:
            return data
    except Exception as exc:
        print(f"[TTS] edge-tts fallback to gTTS: {exc}")
    return synthesize_gtts_mp3(text, voice, tone)

def synthesize_gtts_mp3(text: str, voice: str = "", tone: str = "natural") -> bytes:
    lang = _detect_gtts_lang(text, voice)
    t = (tone or "natural").strip().lower()
    slow = False
    tld = "com"
    if lang == "en":
        if t == "uk_au":
            tld = "co.uk"
        elif t == "bright":
            tld = "com.au"
        elif t == "calm":
            tld = "co.in"
    elif lang == "ja":
        if t in ("uk_au", "bright"):
            tld = "co.jp"
    elif lang == "ko":
        if t in ("uk_au", "bright"):
            tld = "co.kr"
    buf = io.BytesIO()
    try:
        tts = gTTS(text=text, lang=lang, tld=tld, slow=slow)
    except TypeError:
        tts = gTTS(text=text, lang=lang, slow=slow)
    tts.write_to_fp(buf)
    return buf.getvalue()

# __shortcut_api_installed__
import threading
import urllib.request
import urllib.error

def _load_dotenv_key(key_name):
    val = (os.environ.get(key_name) or "").strip()
    if val:
        return val
    env_path = os.path.join(BASE_DIR, ".env")
    if os.path.exists(env_path):
        try:
            with open(env_path, "r", encoding="utf-8") as ef:
                for raw in ef:
                    line = raw.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    if k.strip() == key_name:
                        return v.strip().strip('"').strip("'")
        except Exception:
            pass
    return ""

def _resolve_gemini_key():
    env_key = _load_dotenv_key("GEMINI_API_KEY")
    if env_key and not env_key.startswith("你的"):
        return env_key
    try:
        cfg = load_config()
        if isinstance(cfg, dict) and (cfg.get("apiKey") or "").strip():
            return cfg["apiKey"].strip()
    except Exception:
        pass
    return ""

def _ask_gemini_shortcut(prompt_text):
    api_key = _resolve_gemini_key()
    if not api_key:
        return "尚未設定 Gemini API Key，請先在網頁設定或 .env 填入。"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-lite-latest:generateContent?key={api_key}"
    payload = {
        "contents": [{
            "parts": [{
                "text": "請用繁體中文簡潔回答，適合語音朗讀，避免 Markdown 符號與過長列點：\n" + prompt_text
            }]
        }]
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        cands = data.get("candidates") or []
        parts = (((cands[0] or {}).get("content") or {}).get("parts")) or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
        return text or "目前沒有收到文字回覆。"
    except urllib.error.HTTPError as e:
        return f"Gemini 請求失敗，狀態碼 {e.code}。"
    except Exception as e:
        return f"連線發生錯誤：{e}"

class PocketAIHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=BASE_DIR, **kwargs)

    def _send_json(self, status: int, payload: dict):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            idx_path = os.path.join(BASE_DIR, "index.html")
            if os.path.exists(idx_path):
                with open(idx_path, "rb") as hf:
                    content = hf.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(content)
                return

        
        if parsed.path == "/api/shortcut":
            expected_token = _load_dotenv_key("SHORTCUT_TOKEN") or "pocket-pet-local"
            req_token = (self.headers.get("X-Shortcut-Token") or "").strip()
            length = int(self.headers.get("Content-Length", "0") or "0")
            body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            try:
                payload = json.loads(body) if body.strip().startswith("{") else {"prompt": body}
                if not req_token:
                    req_token = (payload.get("token") or "").strip()
                if req_token != expected_token:
                    self.send_response(401)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.end_headers()
                    self.wfile.write("驗證碼錯誤".encode("utf-8"))
                    return
                prompt_text = (payload.get("prompt") or payload.get("text") or "").strip()
                if not prompt_text:
                    self.send_response(400)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.end_headers()
                    self.wfile.write("沒有收到語音文字內容".encode("utf-8"))
                    return
                reply = _ask_gemini_shortcut(prompt_text)
                raw_out = reply.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(raw_out)))
                self.end_headers()
                self.wfile.write(raw_out)
            except Exception as exc:
                err_out = f"處理失敗：{exc}".encode("utf-8")
                self.send_response(500)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(err_out)))
                self.end_headers()
                self.wfile.write(err_out)
            return

        if parsed.path == "/api/config":
            cfg = load_config()
            self._send_json(200, {"apiKey": cfg.get("apiKey", "")})
            return

        if parsed.path == "/api/gmail/unread":
            try:
                mails = fetch_unread_emails(5)
                self._send_json(200, {"count": len(mails), "mails": mails})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})
            return

        if parsed.path == "/api/tts":
            params = urllib.parse.parse_qs(parsed.query)
            text = (params.get("text", [""])[0] or "").strip()[:300]
            voice = params.get("voice", ["zh-TW-HsiaoChenNeural"])[0]
            rate = params.get("rate", ["+0%"])[0]

            if not text:
                self._send_json(400, {"error": "missing text"})
                return

            try:
                tone = params.get("tone", ["natural"])[0]
                audio_bytes = synthesize_tts_mp3(text, voice, tone, rate)
                if not audio_bytes:
                    raise RuntimeError("empty audio bytes from gTTS")
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Content-Length", str(len(audio_bytes)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(audio_bytes)
                self.wfile.flush()
            except Exception as exc:
                import traceback
                traceback.print_exc()
                err_body = json.dumps({"error": str(exc)}).encode("utf-8")
                try:
                    self.send_response(502)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Content-Length", str(len(err_body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(err_body)
                    self.wfile.flush()
                except Exception:
                    pass
            return

        return super().do_GET()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/config":
            length = int(self.headers.get("Content-Length", "0") or "0")
            body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            try:
                payload = json.loads(body)
                api_key = (payload.get("apiKey") or "").strip()
                cfg = load_config()
                cfg["apiKey"] = api_key
                save_config(cfg)
                self._send_json(200, {"ok": True, "hasKey": bool(api_key)})
            except Exception as exc:
                self._send_json(400, {"error": str(exc)})
            return

        self._send_json(404, {"error": "Not found"})

    def end_headers(self):
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        super().end_headers()

    def log_message(self, format, *args):
        print(f"[HTTP] {self.address_string()} - {format % args}")


    # __shortcut_final_post__
    def do_POST(self):
        import urllib.parse, urllib.request, urllib.error
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/shortcut":
            raw = b"Not found"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        expected_token = (os.environ.get("SHORTCUT_TOKEN") or "").strip()
        env_path = os.path.join(BASE_DIR, ".env")
        if not expected_token and os.path.exists(env_path):
            try:
                with open(env_path, "r", encoding="utf-8") as ef:
                    for raw_line in ef:
                        line = raw_line.strip()
                        if line.startswith("SHORTCUT_TOKEN="):
                            expected_token = line.split("=", 1)[1].strip().strip('"').strip("'")
            except Exception:
                pass
        expected_token = expected_token or "pocket-pet-local"

        req_token = (self.headers.get("X-Shortcut-Token") or "").strip()
        length = int(self.headers.get("Content-Length", "0") or "0")
        body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
        try:
            payload = json.loads(body) if body.strip().startswith("{") else {"prompt": body}
            if not req_token:
                req_token = (payload.get("token") or "").strip()
            if req_token != expected_token:
                raw = "驗證碼錯誤".encode("utf-8")
                self.send_response(401)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            prompt_text = (payload.get("prompt") or payload.get("text") or "").strip()
            if not prompt_text:
                raw = "沒有收到語音文字內容".encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
            if (not api_key or api_key.startswith("你的")) and os.path.exists(env_path):
                try:
                    with open(env_path, "r", encoding="utf-8") as ef:
                        for raw_line in ef:
                            line = raw_line.strip()
                            if line.startswith("GEMINI_API_KEY="):
                                v = line.split("=", 1)[1].strip().strip('"').strip("'")
                                if v and not v.startswith("你的"):
                                    api_key = v
                except Exception:
                    pass
            if not api_key:
                try:
                    cfg = load_config()
                    if isinstance(cfg, dict):
                        api_key = (cfg.get("apiKey") or "").strip()
                except Exception:
                    pass
            if not api_key:
                raw = "尚未設定 Gemini API Key".encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return

            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-lite-latest:generateContent?key={api_key}"
            req_body = json.dumps({"contents": [{"parts": [{"text": "請用繁體中文簡潔回答，適合語音朗讀，避免 Markdown 符號：\n" + prompt_text}]}]}).encode("utf-8")
            req = urllib.request.Request(url, data=req_body, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            cands = data.get("candidates") or []
            parts = (((cands[0] or {}).get("content") or {}).get("parts")) or []
            reply = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip() or "沒有收到文字回覆。"
            raw = reply.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except Exception as exc:
            raw = f"處理失敗：{exc}".encode("utf-8")
            self.send_response(500)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

# __shortcut_attach_method__
def _shortcut_do_POST(self):
    import urllib.parse, urllib.request, urllib.error
    parsed = urllib.parse.urlparse(self.path)
    if parsed.path != "/api/shortcut":
        raw = b"Not found"
        self.send_response(404)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
        return

    expected_token = (os.environ.get("SHORTCUT_TOKEN") or "").strip()
    env_path = os.path.join(BASE_DIR, ".env")
    if not expected_token and os.path.exists(env_path):
        try:
            with open(env_path, "r", encoding="utf-8") as ef:
                for raw_line in ef:
                    line = raw_line.strip()
                    if line.startswith("SHORTCUT_TOKEN="):
                        expected_token = line.split("=", 1)[1].strip().strip('"').strip("'")
        except Exception:
            pass
    expected_token = expected_token or "pocket-pet-local"

    req_token = (self.headers.get("X-Shortcut-Token") or "").strip()
    length = int(self.headers.get("Content-Length", "0") or "0")
    body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
    try:
        payload = json.loads(body) if body.strip().startswith("{") else {"prompt": body}
        if not req_token:
            req_token = (payload.get("token") or "").strip()
        if req_token != expected_token:
            raw = "驗證碼錯誤".encode("utf-8")
            self.send_response(401)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        prompt_text = (payload.get("prompt") or payload.get("text") or "").strip()
        if not prompt_text:
            raw = "沒有收到語音文字內容".encode("utf-8")
            self.send_response(400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
        if (not api_key or api_key.startswith("你的")) and os.path.exists(env_path):
            try:
                with open(env_path, "r", encoding="utf-8") as ef:
                    for raw_line in ef:
                        line = raw_line.strip()
                        if line.startswith("GEMINI_API_KEY="):
                            v = line.split("=", 1)[1].strip().strip('"').strip("'")
                            if v and not v.startswith("你的"):
                                api_key = v
            except Exception:
                pass
        if not api_key:
            try:
                cfg = load_config()
                if isinstance(cfg, dict):
                    api_key = (cfg.get("apiKey") or "").strip()
            except Exception:
                pass
        if not api_key:
            raw = "尚未設定 Gemini API Key".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return

        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-flash-lite-latest:generateContent?key={api_key}"
        req_body = json.dumps({"contents": [{"parts": [{"text": "請用繁體中文簡潔回答，適合語音朗讀，避免 Markdown 符號：\n" + prompt_text}]}]}).encode("utf-8")
        req = urllib.request.Request(url, data=req_body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=25) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        cands = data.get("candidates") or []
        parts = (((cands[0] or {}).get("content") or {}).get("parts")) or []
        reply = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip() or "沒有收到文字回覆。"
        raw = reply.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
    except Exception as exc:
        raw = f"處理失敗：{exc}".encode("utf-8")
        self.send_response(500)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

PocketAIHandler.do_POST = _shortcut_do_POST

if __name__ == "__main__":
    cert_path = os.path.join(BASE_DIR, "cert.pem")
    key_path = os.path.join(BASE_DIR, "key.pem")
    server = ThreadingHTTPServer((HOST, PORT), PocketAIHandler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert_path, key_path)
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    print(f"HTTPS + HsiaoChen TTS + Gmail API + Backend Config running on https://192.168.0.25:{PORT}")
    def _run_shortcut_http():
        try:
            sh_srv = ThreadingHTTPServer((HOST, 8445), PocketAIHandler)
            print("Shortcut HTTP endpoint running on http://192.168.0.25:8445/api/shortcut")
            sh_srv.serve_forever()
        except Exception as e:
            print(f"Shortcut HTTP 8445 啟動略過或失敗：{e}")

    threading.Thread(target=_run_shortcut_http, daemon=True).start()
    server.serve_forever()
