"""Publish only cloud.wordp on origin/main, leaving the user's index alone."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading

ROOT = Path(__file__).resolve().parent
LIMIT = 16 * 1024 * 1024
LOCK = threading.Lock()
FILE = "cloud.wordp"


def validate(data):
    if not (isinstance(data, dict) and data.get("app") == "dictation-archive"
            and data.get("version") == 3 and isinstance(data.get("archives"), list)
            and isinstance(data.get("homeOrder"), list)
            and all(isinstance(data.get(k), dict) for k in ("checkin", "activity", "settings"))):
        raise ValueError("存档格式无效，请检查文件。")


def sync(request):
    with LOCK, tempfile.TemporaryDirectory() as folder:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(folder) / "index"),
                   GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never")

        def git(*args, body=None):
            try:
                return subprocess.run(
                    ["git", *args], input=body or b"", cwd=ROOT, env=env,
                    capture_output=True, check=True, timeout=45
                ).stdout.decode("utf-8").strip()
            except FileNotFoundError:
                raise ValueError("未找到 Git，请检查 PATH。") from None
            except subprocess.TimeoutExpired:
                raise ValueError("Git 超时，请检查网络并核对云端状态。") from None
            except subprocess.CalledProcessError:
                if args[0] == "push":
                    raise ValueError("推送失败，请检查写入权限或重新获取云端版本。") from None
                raise ValueError(f"Git {args[0]} 失败，请检查仓库、网络和 Git 登录。") from None

        git("fetch", "--no-tags", "--no-write-fetch-head", "origin",
            "refs/heads/main:refs/remotes/origin/main")
        parent = git("rev-parse", "--verify", "refs/remotes/origin/main^{commit}")
        entry = git("ls-tree", parent, "--", FILE)
        revision = entry.split()[2] if entry else ""
        if request["action"] == "download":
            if not revision:
                raise ValueError("云端暂无存档，请先在有数据的电脑上传。")
            if int(git("cat-file", "-s", revision)) > LIMIT:
                raise ValueError("云存档过大。")
            data = json.loads(git("cat-file", "blob", revision))
            validate(data)
            return {"revision": revision, "data": data}

        data = request.get("data")
        validate(data)
        if not data["archives"]:
            raise ValueError("不能用空词库覆盖云端。")
        if revision != request.get("revision", ""):
            return {"conflict": True, "revision": revision}
        content = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
        blob = git("hash-object", "-w", "--stdin", body=content)
        git("read-tree", parent)
        git("update-index", "--add", "--cacheinfo", f"100644,{blob},{FILE}")
        tree = git("write-tree")
        commit = git("-c", "user.name=Word-passer", "-c", "user.email=word-passer@localhost",
                     "commit-tree", tree, "-p", parent, "-m", "Update cloud.wordp")
        git("push", "origin", f"{commit}:refs/heads/main")
        return {"revision": blob}
