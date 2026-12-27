# UI-фразы (2+ англ. слова) в клиенте QwenDive
import re, json, io

files = [
    r"S:\llm-builds\_src\QwenDive\client\qwendive_app.py",
    r"S:\llm-builds\_src\QwenDive\client\feedback_ui.py",
]
out = {}
for f in files:
    src = io.open(f, encoding="utf-8").read()
    for ln, line in enumerate(src.splitlines(), 1):
        for m in re.finditer(r'"([^"\\\n]{6,160})"', line):
            s = m.group(1)
            # фраза: 2+ слов, буквы, без явного кода
            words = re.findall(r"[A-Za-z]+", s)
            if len(words) >= 2 and not s.startswith(("/", "\\", "http", "%(", "QW", "--")) and "import" not in s and not re.search(r"[{}<>=]", s):
                out.setdefault(s, []).append(f"{f.split(chr(92))[-1]}:{ln}")
for s in sorted(out, key=lambda x: -len(out[x])):
    print(f"{len(out[s])}x\t{s}\t\t{out[s][0]}")
