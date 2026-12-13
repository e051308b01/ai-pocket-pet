import re as _re_of

def _sanitize_ollama_reply(txt):
    s = (txt or "").strip()
    s = _re_of.sub(r"^(?:對方|小精靈|AI|助理|助手)\s*[:：]\s*", "", s).strip()
    # 若模型開始自編「使用者：」或「對方：」多輪對話腳本，截斷到第一段真實回覆為止
    cut = _re_of.search(r"\n?\s*(?:使用者|對方|用戶|User|Assistant)\s*[:：]", s)
    if cut:
        s = s[:cut.start()].strip()
    return s or "本機模型目前沒有產生回覆。"

import os
import json
import urllib.request


def pick_ollama_model():
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            models = []
            for m in (data.get("models") or []):
                if isinstance(m, dict):
                    name = m.get("name") or m.get("model")
                    if name:
                        models.append(name)
            for pref in ("qwen2.5:3b", "gemma3:4b", "qwen2.5:7b"):
                if pref in models:
                    return pref
            return models[0] if models else "qwen2.5:3b"
    except Exception:
        return "qwen2.5:3b"


def _load_ollama_web_key():
    key = (os.environ.get("OLLAMA_API_KEY") or "").strip()
    if key:
        return key
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if os.path.exists(env_path):
        try:
            with open(env_path, "r", encoding="utf-8") as ef:
                for line in ef:
                    s = line.strip()
                    if not s or s.startswith("#") or "=" not in s:
                        continue
                    k, v = s.split("=", 1)
                    if k.strip() == "OLLAMA_API_KEY":
                        return v.strip().strip("\"\'")
        except Exception:
            pass
    return ""

def _google_news_rss_search(query_str, max_results=3):
    import html as _html, re as _re, urllib.parse as _up, xml.etree.ElementTree as _ET
    q = (query_str or "").strip()
    if not q:
        return ""
    url = f"https://news.google.com/rss/search?q={_up.quote_plus(q)}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            xml_bytes = resp.read()
        root = _ET.fromstring(xml_bytes)
        items = root.findall(".//item")
        lines = []
        for idx, it in enumerate(items[:max_results], 1):
            title = _re.sub(r"<[^>]+>", "", _html.unescape((it.findtext("title") or ""))).strip()[:90]
            pub = (it.findtext("pubDate") or "").strip()[:22]
            if title:
                lines.append(f"{idx}. {title}" + (f" [{pub}]" if pub else ""))
        return "\n".join(lines) if lines else ""
    except Exception:
        return ""

def _ddg_fallback_search(query_str, max_results=3):
    import html as _html, re as _re, urllib.parse as _up
    q = (query_str or "").strip()
    if not q:
        return ""
    url = "https://html.duckduckgo.com/html/?q=" + _up.quote_plus(q)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw_html = resp.read().decode("utf-8", errors="ignore")
        titles = _re.findall(r'class="result__a"[^>]*>(.*?)</a>', raw_html, flags=_re.S)
        snippets = _re.findall(r'class="result__snippet"[^>]*>(.*?)</(?:a|div)>', raw_html, flags=_re.S)
        lines = []
        for idx in range(min(max_results, len(titles))):
            t = _re.sub(r"<[^>]+>", "", _html.unescape(titles[idx])).strip()[:80]
            s = _re.sub(r"<[^>]+>", "", _html.unescape(snippets[idx] if idx < len(snippets) else "")).strip()[:180]
            if t or s:
                lines.append(f"{idx+1}. {t}：{s}")
        if lines:
            return "\n".join(lines)
    except Exception:
        pass

    rss_out = _google_news_rss_search(q, max_results=max_results)
    if rss_out:
        return rss_out
    return "未查到相關網路結果。"

def _exec_ollama_web_search(query_str, api_key, max_results=3):
    q = (query_str or "").strip()
    if not q:
        return ""
    if api_key:
        body = json.dumps({"query": q, "max_results": max_results}).encode("utf-8")
        req = urllib.request.Request(
            "https://ollama.com/api/web_search",
            data=body,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "ai-pocket-pet/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            items = raw.get("results") or raw.get("data") or []
            if isinstance(items, list) and items:
                lines = []
                for idx, it in enumerate(items[:max_results], 1):
                    if not isinstance(it, dict):
                        continue
                    title = str(it.get("title") or "").strip()[:80]
                    snippet = str(it.get("content") or it.get("snippet") or it.get("description") or "").strip()[:180]
                    url = str(it.get("url") or "").strip()[:120]
                    lines.append(f"{idx}. {title}：{snippet}" + (f" ({url})" if url else ""))
                if lines:
                    return "\n".join(lines)
        except Exception as exc:
            print(f"[WEB_SEARCH] ollama api fallback due to: {exc}", flush=True)
    return _ddg_fallback_search(q, max_results=max_results)

_WEB_SEARCH_TOOL = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web for current news, real-time facts, schedules, prices, or external information not known locally.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Concise search query keywords",
                    }
                },
                "required": ["query"],
            },
        },
    }
]

def _post_ollama_chat(payload, timeout_sec=45):
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
        return json.loads(resp.read().decode("utf-8"))

def _extract_inline_tool_call(text_s):
    import json as _json, re as _re
    s = (text_s or "").strip()
    if not s:
        return None
    cleaned = _re.sub(r"^```(?:json)?\s*|\s*```$", "", s, flags=_re.I | _re.S).strip()
    candidates = [cleaned]
    m = _re.search(r"\{[\s\S]*\"name\"\s*:\s*\"web_search\"[\s\S]*\}", cleaned)
    if m:
        candidates.insert(0, m.group(0))
    for cand in candidates:
        try:
            obj = _json.loads(cand)
            if isinstance(obj, dict) and obj.get("name") == "web_search":
                args = obj.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = _json.loads(args)
                    except Exception:
                        args = {}
                if isinstance(args, dict):
                    return args
        except Exception:
            continue
    return None

def ask_ollama_fallback(prompt_text, model_name=None):
    target_model = model_name or pick_ollama_model()
    web_key = _load_ollama_web_key()
    use_tools = bool(web_key)

    messages = [
        {
            "role": "system",
            "content": "請用繁體中文簡潔回答，適合語音朗讀，避免 Markdown 符號與過長列點。需要即時資訊或外部事實時可呼叫 web_search 工具。",
        },
        {
            "role": "user",
            "content": prompt_text or "你好",
        },
    ]

    max_tool_rounds = 2
    for _ in range(max_tool_rounds + 1):
        payload = {
            "model": target_model,
            "stream": False,
            "messages": messages,
            "options": {"temperature": 0.7},
        }
        if use_tools:
            payload["tools"] = _WEB_SEARCH_TOOL

        try:
            data = _post_ollama_chat(payload, timeout_sec=45)
        except Exception:
            if use_tools:
                use_tools = False
                continue
            raise

        msg = (data.get("message") or {}) if isinstance(data, dict) else {}
        tool_calls = msg.get("tool_calls") or []
        content = (msg.get("content") or "").strip()

        inline_args = _extract_inline_tool_call(content) if (use_tools and not tool_calls) else None
        if use_tools and ((isinstance(tool_calls, list) and len(tool_calls) > 0) or inline_args is not None):
            if inline_args is not None and not tool_calls:
                tool_calls = [{"function": {"name": "web_search", "arguments": inline_args}}]
            messages.append(msg)
            for tc in tool_calls[:2]:
                fn = (tc.get("function") or {}) if isinstance(tc, dict) else {}
                fname = fn.get("name") or ""
                args = fn.get("arguments") or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except Exception:
                        args = {}
                if fname == "web_search":
                    q_val = str((args or {}).get("query") or prompt_text or "").strip()
                    print(f"[WEB_SEARCH] query={q_val!r}", flush=True)
                    search_out = _exec_ollama_web_search(q_val, web_key, max_results=3)
                    print(f"[WEB_SEARCH] result_len={len(search_out)}", flush=True)
                    messages.append({
                        "role": "tool",
                        "content": search_out,
                    })
            continue

        return _sanitize_ollama_reply(content)

    return _sanitize_ollama_reply("")
