#!/usr/bin/env python3
"""Local static server + dictionary lookup proxy for 听写存档.

Run:
    python3 server.py --port 8787

The dictionary endpoint uses Youdao's public dictionary JSON response and
caches the parsed result in .cache/lookups.json.  This keeps browser requests
same-origin and avoids exposing a third-party endpoint directly to the page.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import cloud
import textbook
from concurrent.futures import ThreadPoolExecutor, as_completed
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / ".cache"
CACHE_PATH = CACHE_DIR / "lookups.json"
SOURCE_NAME = "有道词典"
YOUDAO_URL = "https://dict.youdao.com/jsonapi?q={}"
SOURCE_BASE = "https://dict.youdao.com/result?word={}&lang=en"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
MAX_WORD_LENGTH = 80
MAX_BATCH_WORDS = 60
FETCH_TIMEOUT = 9
POS_RE = re.compile(
    r"^\s*((?:[A-Za-z]{1,12}\.)+(?:\s*[&/]\s*[A-Za-z]{1,12}\.)*)\s*"
)

_cache: dict[str, dict] = {}
_cache_lock = threading.Lock()
_cache_dirty = False


def clean_text(value: object) -> str:
    text = str(value).replace("\u3000", " ").strip()
    return re.sub(r"\s+", " ", text)


def split_pos(text: str) -> tuple[str, str]:
    match = POS_RE.match(text)
    if not match:
        return "", text.strip()
    pos = re.sub(r"\s+", "", match.group(1))
    return pos, text[match.end():].strip()


def parse_youdao(data: dict, word: str) -> dict:
    ec = data.get("ec") or {}
    source_obj = ec.get("source") or {}
    source = clean_text(source_obj.get("name") or SOURCE_NAME) or SOURCE_NAME

    entries: list[dict] = []
    seen: set[tuple[str, str]] = set()
    phonetic = {"us": "", "uk": ""}

    raw_words = ec.get("word") or []
    if isinstance(raw_words, dict):
        raw_words = [raw_words]

    for item in raw_words:
        if not isinstance(item, dict):
            continue
        if not phonetic["us"] and item.get("usphone"):
            phonetic["us"] = clean_text(item["usphone"])
        if not phonetic["uk"] and item.get("ukphone"):
            phonetic["uk"] = clean_text(item["ukphone"])

        raw_trs = item.get("trs") or []
        if isinstance(raw_trs, dict):
            raw_trs = [raw_trs]
        for trs in raw_trs:
            if not isinstance(trs, dict):
                continue
            raw_tr = trs.get("tr") or []
            if isinstance(raw_tr, dict):
                raw_tr = [raw_tr]
            fragments: list[str] = []
            for tr in raw_tr:
                if not isinstance(tr, dict):
                    continue
                level = tr.get("l") or {}
                items = level.get("i") or []
                if isinstance(items, str):
                    items = [items]
                for value in items:
                    cleaned = clean_text(value)
                    if cleaned:
                        fragments.append(cleaned)
            if not fragments:
                continue
            raw_meaning = "；".join(fragments)
            pos, meaning = split_pos(raw_meaning)
            # Proper-name senses add noise for vocabulary study.
            segments = [part.strip() for part in meaning.split("；")]
            segments = [
                part for part in segments
                if part and "人名" not in part and not part.startswith("【名】")
            ]
            meaning = "；".join(segments).strip()
            if not meaning:
                continue
            if not pos and " " in word.strip():
                pos = "phr."
            key = (pos, meaning)
            if key in seen:
                continue
            seen.add(key)
            entries.append({"pos": pos, "meaning": meaning})
            if len(entries) >= 8:
                break
        if len(entries) >= 8:
            break

    # A few entries only expose a phonetic in the smaller "simple" block.
    if not phonetic["us"] and not phonetic["uk"]:
        simple = data.get("simple") or {}
        raw_words = simple.get("word") or []
        if isinstance(raw_words, dict):
            raw_words = [raw_words]
        for item in raw_words:
            if not isinstance(item, dict):
                continue
            if item.get("usphone"):
                phonetic["us"] = clean_text(item["usphone"])
            if item.get("ukphone"):
                phonetic["uk"] = clean_text(item["ukphone"])

    return {
        "word": word.strip(),
        "source": source,
        "sourceUrl": SOURCE_BASE.format(urllib.parse.quote(word.strip())),
        "phonetic": phonetic,
        "entries": entries,
        "fetchedAt": int(time.time()),
    }


def load_cache() -> None:
    global _cache
    try:
        if CACHE_PATH.exists():
            data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                _cache = data
    except Exception as exc:  # noqa: BLE001 - a corrupt cache should not stop the app
        print(f"[cache] ignored corrupt cache: {exc}", flush=True)


def save_cache(force: bool = False) -> None:
    global _cache_dirty
    with _cache_lock:
        if not _cache_dirty and not force:
            return
        try:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            temp = CACHE_PATH.with_suffix(".tmp")
            temp.write_text(
                json.dumps(_cache, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(temp, CACHE_PATH)
            _cache_dirty = False
        except Exception as exc:  # noqa: BLE001
            print(f"[cache] write failed: {exc}", flush=True)


def cache_get(key: str) -> dict | None:
    with _cache_lock:
        value = _cache.get(key)
        return value if isinstance(value, dict) else None


def cache_put(key: str, value: dict) -> None:
    global _cache_dirty
    with _cache_lock:
        _cache[key] = value
        _cache_dirty = True


def fetch_word(word: str) -> dict:
    key = word.strip().lower()
    cached = cache_get(key)
    if cached:
        return cached

    request = urllib.request.Request(
        YOUDAO_URL.format(urllib.parse.quote(word.strip())),
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json,text/plain,*/*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Referer": "https://dict.youdao.com/",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT) as response:
            body = response.read()
            if response.status != 200:
                raise RuntimeError(f"upstream HTTP {response.status}")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"upstream HTTP {exc.code}") from exc
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"upstream request failed: {exc}") from exc

    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("upstream returned invalid JSON") from exc

    result = parse_youdao(data, word)
    if result["entries"]:
        cache_put(key, result)
    return result


def sanitize_word(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    word = value.strip()
    if not word or len(word) > MAX_WORD_LENGTH:
        return None
    return word


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, fmt, *args):  # noqa: A003 - stdlib signature
        # Keep the terminal quiet; errors are sent to the browser.
        return

    def send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 - stdlib signature
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/health":
            self.send_json({"ok": True, "source": SOURCE_NAME, "ocr": os.name == "nt"})
            return
        if parsed.path == "/api/lookup":
            params = urllib.parse.parse_qs(parsed.query)
            word = sanitize_word((params.get("word") or [""])[0])
            if not word:
                self.send_json({"error": "invalid word"}, 400)
                return
            try:
                result = fetch_word(word)
                save_cache()
                self.send_json(result)
            except Exception as exc:  # noqa: BLE001
                self.send_json({"error": "lookup failed", "detail": str(exc)[:240]}, 502)
            return
        if parsed.path not in ("/", "/index.html", "/icon.svg"):
            self.send_error(404)
            return
        super().do_GET()

    def do_POST(self):  # noqa: N802 - stdlib signature
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/api/cloud", "/api/textbook"):
            is_image = parsed.path == "/api/textbook"
            host = self.headers.get("Host")
            port = self.server.server_port
            if (host not in (f"127.0.0.1:{port}", f"localhost:{port}")
                    or self.headers.get("Origin") != f"http://{host}"
                    or self.headers.get_content_type() != ("image/png" if is_image else "application/json")):
                self.send_json({"error": "请通过本机启动器打开页面。"}, 403)
                return
            try:
                size = int(self.headers.get("Content-Length", 0))
                if is_image:
                    if not 0 < size <= textbook.MAX_BYTES:
                        raise ValueError("图片过大，请截取词表区域。")
                    self.send_json({"words": textbook.recognize(self.rfile.read(size))})
                    return
                if not 0 < size <= cloud.LIMIT:
                    raise ValueError("存档大小无效或超过 16 MB。")
                request = json.loads(self.rfile.read(size))
                if not isinstance(request, dict) or request.get("action") not in ("upload", "download"):
                    raise ValueError("未知同步操作。")
                result = cloud.sync(request)
            except (ValueError, OSError) as exc:
                self.send_json({"error": str(exc)}, 400)
                return
            self.send_json(result)
            return
        if parsed.path != "/api/lookup-batch":
            self.send_error(404)
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > 100_000:
            self.send_json({"error": "invalid body"}, 413)
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:  # noqa: BLE001
            self.send_json({"error": "invalid json"}, 400)
            return

        raw_words = payload.get("words") if isinstance(payload, dict) else None
        if not isinstance(raw_words, list):
            self.send_json({"error": "words must be an array"}, 400)
            return

        words: list[str] = []
        seen: set[str] = set()
        for value in raw_words:
            word = sanitize_word(value)
            if not word:
                continue
            key = word.lower()
            if key in seen:
                continue
            seen.add(key)
            words.append(word)
            if len(words) >= MAX_BATCH_WORDS:
                break

        results: dict[str, dict] = {}
        errors: dict[str, str] = {}
        # A small pool keeps a 20–30 word import fast without hammering Youdao.
        with ThreadPoolExecutor(max_workers=3) as pool:
            futures = {pool.submit(fetch_word, word): word for word in words}
            for future in as_completed(futures):
                word = futures[future]
                try:
                    results[word.lower()] = future.result()
                except Exception as exc:  # noqa: BLE001
                    errors[word] = str(exc)[:160]

        save_cache()
        self.send_json(
            {
                "source": SOURCE_NAME,
                "results": results,
                "errors": errors,
            }
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="听写存档 local server")
    parser.add_argument("--open", action="store_true", help="open the default browser")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8787, help="port (default: 8787)")
    args = parser.parse_args()

    load_cache()
    ThreadingHTTPServer.allow_reuse_address = os.name != "nt"
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.daemon_threads = True
    if args.open and os.environ.get("WORDPASSER_NO_BROWSER") != "1":
        webbrowser.open(f"http://127.0.0.1:{args.port}/")
    print(f"听写存档：http://127.0.0.1:{args.port}/", flush=True)
    print(f"释义来源：{SOURCE_NAME}（本地代理缓存）", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        save_cache(force=True)


if __name__ == "__main__":
    main()
