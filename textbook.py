"""Read printed vocabulary lists locally with the Windows OCR engine."""

import json
import os
import re
import subprocess
import threading
import unicodedata
from pathlib import Path


MAX_BYTES = 16 * 1024 * 1024
_lock = threading.Lock()

# Windows PowerShell has the .NET WinRT bridge. Only this fixed command is
# executed. Image bytes go through stdin and never enter command text or a file.
_RECOGNIZE = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetGenericArguments().Count -eq 1 -and
    $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation?1'
} | Select-Object -First 1
function Wait-Operation($operation, [Type]$type) {
    $task = $asTask.MakeGenericMethod($type).Invoke($null, @($operation))
    $task.GetAwaiter().GetResult()
}
$languages = [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages
$english = $languages | Where-Object LanguageTag -like 'en-*' | Select-Object -First 1
$chinese = $languages | Where-Object LanguageTag -like 'zh-Hans*' | Select-Object -First 1
if (!$english) { exit 2 }
$memory = [IO.MemoryStream]::new()
[Console]::OpenStandardInput().CopyTo($memory)
$memory.Position = 0
$stream = [IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($memory)
$decoder = Wait-Operation ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
if ($decoder.PixelWidth -gt 4096 -or $decoder.PixelHeight -gt 4096) { exit 3 }
$bitmap = Wait-Operation ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
function Read-Page($language) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($language)
    Wait-Operation ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
}
$result = Read-Page $english
$lines = @(foreach ($line in $result.Lines) {
    $words = @(foreach ($word in $line.Words) {
        $r = $word.BoundingRect
        ,@($word.Text, $r.X, $r.Y, $r.Width, $r.Height)
    })
    ,$words
})
$mask = @(if ($chinese) {
    foreach ($line in (Read-Page $chinese).Lines) {
        foreach ($word in $line.Words) {
            if ($word.Text -match '[\u3400-\u9fff]') {
                $r = $word.BoundingRect
                ,@($r.X, $r.Y, $r.Width, $r.Height)
            }
        }
    }
})
ConvertTo-Json -InputObject @{lines=$lines; mask=$mask} -Compress -Depth 5
"""


_POS = re.compile(
    r"(?:^|\s)(?:a(?=\s*\.)|n|v|vt|vi|adj|adv|prep|pron|conj|num|art|det|int|interj|aux|"
    r"modal|abbr|pl|phr|phrase|excl|linking v|un|cn)\b(?=\s*\.|\s*$)", re.I
)
_UNIT = re.compile(r"^(?:unit|module|lesson|section|page)\s*(?:\d+|[a-z]\b)", re.I)
_HEADING = re.compile(
    r"(?i:(?:new |key )?(?:word list|words? (?:and|&) (?:expressions|phrases))|"
    r"(?:new|key) (?:vocabulary|words|expressions|phrases))|Vocabulary|Words|Pronunciation|Meaning"
)


def headword(line: str) -> str:
    """Keep the English head of a textbook entry, including multi-word phrases."""
    text = unicodedata.normalize("NFKC", line).strip()
    text = re.sub(r"^[\s\d.*•·★☆▲△◆\-()、:]+", "", text)
    if _UNIT.match(text) or _HEADING.fullmatch(text):
        return ""
    text = re.split(r"[/\\[\]()|:;,\u3400-\u9fff]", text, maxsplit=1)[0]
    text = _POS.split(text, maxsplit=1)[0].strip()
    text = re.sub(r"\s*['‘’]\s*", "'", text)
    text = re.sub(r"\s*[-‑‐]\s*", "-", text)
    words = []
    for token in text.split():
        if not re.fullmatch(r"[a-zA-Z]+(?:[-'.][a-zA-Z]+)*\.?", token):
            break
        words.append(token)
    result = " ".join(words)
    return result if 0 < len(result) <= 80 else ""


def extract_words(lines: list, mask: list) -> list[str]:
    # A wide space after "Unit 2" can put its title in a separate OCR line.
    # OCR may deliver the fragments out of order, so find headers first.
    headers = [line[0] for line in lines if line and _UNIT.match(" ".join(w[0] for w in line))]
    # The English engine sometimes reads Chinese glosses as Latin letters.
    # Stop at the first overlapping Han character, even on lines without a POS.
    candidates = []
    for line in lines:
        if not line:
            continue
        _, left, top, _, h = line[0]
        if any(0 < left - x < width + 6 * height and y <= top + h / 2 <= y + height
               for _, x, y, width, height in headers):
            continue
        parts = []
        for token, x, y, width, height in line:
            if any(x <= cx + cw / 2 <= x + width and cy <= y + height / 2 <= cy + ch
                   for cx, cy, cw, ch in mask):
                break
            parts.append(token)
        word = headword(" ".join(parts))
        if word:
            candidates.append(word)
    return candidates


def recognize(image: bytes) -> list[str]:
    if os.name != "nt":
        raise ValueError("图片识词需要在 Windows 上启动本地服务。")
    if not image.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("图片格式错误，请重新选择图片。")
    if not _lock.acquire(blocking=False):
        raise ValueError("上一张图片仍在识别，请稍后重试。")
    try:
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        process = subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", _RECOGNIZE],
            input=image, capture_output=True, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if process.returncode == 2:
            raise ValueError("此电脑缺少 Windows 英文 OCR 语言包，仍可手动输入。")
        if process.returncode == 3:
            raise ValueError("图片尺寸过大，请截取词表区域。")
        if process.returncode:
            raise ValueError("Windows 识别失败，请尝试更清晰的截图。")
        return extract_words(**json.loads(process.stdout))
    except subprocess.TimeoutExpired:
        raise ValueError("图片识别超时，请按栏截图后重试。") from None
    except (OSError, json.JSONDecodeError):
        raise ValueError("无法使用 Windows 图片识别，请检查本地服务。") from None
    finally:
        _lock.release()
