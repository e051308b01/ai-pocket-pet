import json, urllib.request

payload = {
    "model": "qwen2.5:3b",
    "stream": False,
    "messages": [
        {"role": "system", "content": "請用繁體中文簡潔回答，不要用 Markdown。"},
        {"role": "user", "content": "用一句話跟我打招呼"}
    ]
}
req = urllib.request.Request(
    "http://127.0.0.1:11434/api/chat",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST"
)
with urllib.request.urlopen(req, timeout=45) as resp:
    data = json.loads(resp.read().decode("utf-8"))
    print("OLLAMA_REPLY:", (data.get("message") or {}).get("content", "").strip())
