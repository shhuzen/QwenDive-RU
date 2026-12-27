# Извлечение UI-строк клиента QwenDive для перевода (уникальные, только англ. тексты)
import re, json, io, sys

files = [
    r"S:\llm-builds\_src\QwenDive\client\qwendive_app.py",
    r"S:\llm-builds\_src\QwenDive\client\feedback_ui.py",
]
pat = re.compile(r'"([^"\\]{4,120})"|\'([^\'\\]{4,120})\'')
ui_hints = re.compile(r'setText|setToolTip|setWindowTitle|setPlaceholderText|QLabel|QPushButton|QAction|addAction|QMessageBox|QMenu|setText\(|setTitle|setStatusTip|setWhatsThis|tray|Tray|menu|Menu|Tooltip|tip|label|button|Button|status|Status|title|Title')
out = {}
for f in files:
    src = io.open(f, encoding="utf-8").read()
    for ln, line in enumerate(src.splitlines(), 1):
        if not ui_hints.search(line):
            continue
        for m in pat.finditer(line):
            s = m.group(1) or m.group(2) or ""
            # только буквы/пробелы/пунктуация - не код-фрагменты
            if re.fullmatch(r"[A-Za-z0-9 ,.:;!?&()/\\'\"%-]{4,120}", s) and re.search(r"[A-Za-z]{3}", s):
                out.setdefault(s, []).append(f"{f.split(chr(92))[-1]}:{ln}")
print(json.dumps(out, indent=1, ensure_ascii=False))
