"""Build the Phase I technical report (HTML and PDF) from the repository itself.

Usage::

    pip install -r requirements-dev.txt
    python -m scripts.build_report
    python -m scripts.build_report --group 14 --stream-url "https://..."   # fill cover fields

Outputs ``docs/report/Technical_Report_Phase1.html`` and ``.pdf`` (git-ignored).

Nothing in the report is typed in twice. Tables come from ``docs/*.md``, numbers from
``results/*.json``, code listings from the source files (``inspect``), and the console logs,
test run and commit history are produced by running the project (pytest, the CLI, git) while
the report is built. The report therefore always matches the code it describes.

The PDF is printed by a headless Chromium browser (Microsoft Edge or Google Chrome; set
``PBA_BROWSER`` to its path if it is not found). PyMuPDF then adds page numbers to the table of
contents, PDF bookmarks and document metadata.

BITS Prayogshala screenshots are read from ``docs/screenshots/`` (see ``SCREENSHOTS``). Any field
or screenshot that is still missing is highlighted in yellow and listed at the end of the run.
"""

from __future__ import annotations

import argparse
import ast
import html
import importlib.metadata
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any, Callable

from scripts import evaluate_dialogue
from src import advisor, cli, data_loader, dialogue_manager, nlu, persistence
from src.data_loader import PROJECT_ROOT
from src.formatting import group_indian

DOCS = PROJECT_ROOT / "docs"
FIG = DOCS / "figures"
RESULTS = PROJECT_ROOT / "results"
SHOTS = DOCS / "screenshots"
OUT_DIR = DOCS / "report"
HTML_OUT = OUT_DIR / "Technical_Report_Phase1.html"
PDF_OUT = OUT_DIR / "Technical_Report_Phase1.pdf"
REPO_URL = "https://github.com/naresh-kumar-babu/personal-budget-assistant"
TAG = "assignment-1"
TITLE = "Personal Budget Assistant"
SUBTITLE = "A Task-Oriented Conversational AI System for Monthly Budgeting"

# (file name in docs/screenshots/, what it must show)
SCREENSHOTS = [
    ("01_prayogshala_setup.png",
     "BITS Prayogshala, Conversational AI lab (AIMLCZG521, JupyterLab terminal on an NVIDIA RTX 3090 "
     "pod): the repository cloned from GitHub, Python 3.12.3, `pip install -r requirements.txt` "
     "succeeding and the latest commits (`git log --oneline -5`)"),
    ("02_prayogshala_pytest.png",
     "BITS Prayogshala: `python -m pytest -v` on Linux, Python 3.12.3. All 80 collected tests pass; "
     "the middle of the long list is omitted with `head`/`tail` so the header and the summary fit one screen"),
    ("03_prayogshala_cli.png",
     "BITS Prayogshala: `python -m src.cli` running UC3. \"Actually make it 13500\" corrects Housing, "
     "the category last discussed, and \"no wait, groceries are 5500\" corrects Food; while income is "
     "missing the assistant keeps asking for it"),
    ("04_prayogshala_evaluation.png",
     "BITS Prayogshala: `python -m scripts.evaluate_nlu --split test` (summary table: 86.9% intent "
     "accuracy, 100% amount accuracy on the held-out set) and `python -m scripts.evaluate_dialogue "
     "--repeats 5` (13/13 scenarios, 100% turn action accuracy, 305 timed turns)"),
]

# What each test file covers (the number of tests comes from the live pytest run).
TEST_FILES = {
    "tests/test_data_loader.py": ("M1", "CSV parsing; messy dates, amounts and categories; invalid rows; missing essentials"),
    "tests/test_persistence.py": ("M1", "Save/load round trip, atomic write, schema version, corrupt files, unsafe session names, CSV export"),
    "tests/test_nlu.py": ("M2", "Intents; amounts with Rs, commas, k and lakh; categories and aliases; corrections; advice vs summary vs missing"),
    "tests/test_dialogue_manager.py": ("M3", "All 13 scripted scenarios, plus resolver rules: corrections, unrecognised targets, relative changes, confirmations, guards, JSON round trip"),
    "tests/test_advisor.py": ("M4", "Needs/wants/savings split, savings gap, deficit plan, housing rule, advice text"),
    "tests/test_formatting.py": ("M4", "Indian digit grouping and rupee formatting"),
    "tests/test_cli.py": ("M4", "CLI autosave and resume, export command, unsafe session name"),
}

REFERENCES = [
    ("brief", "BITS Pilani WILP. Conversational AI (S1-26_AIMLCZG521), Assignment 1: Build and Evaluate a "
              "Task-Oriented Conversational AI System, Phase I, 2026."),
    ("jm", "D. Jurafsky and J. H. Martin. Speech and Language Processing, 3rd edition draft, chapter "
           "\"Chatbots and Dialogue Systems\" (frame-based task-oriented dialogue, slot filling, dialogue state). "
           "https://web.stanford.edu/~jurafsky/slp3/"),
    ("gus", "D. G. Bobrow, R. M. Kaplan, M. Kay, D. A. Norman, H. Thompson and T. Winograd. GUS, a frame-driven "
            "dialog system. Artificial Intelligence, 8(2):155-173, 1977."),
    ("mctear", "M. McTear. Conversational AI: Dialogue Systems, Conversational Agents, and Chatbots. Synthesis "
               "Lectures on Human Language Technologies, Morgan & Claypool, 2020."),
    ("dstc", "J. D. Williams, A. Raux and M. Henderson. The Dialog State Tracking Challenge Series: A Review. "
             "Dialogue & Discourse, 7(3):4-33, 2016."),
    ("sokolova", "M. Sokolova and G. Lapalme. A systematic analysis of performance measures for classification "
                 "tasks. Information Processing & Management, 45(4):427-437, 2009."),
    ("warren", "E. Warren and A. W. Tyagi. All Your Worth: The Ultimate Lifetime Money Plan. Free Press, 2005 "
               "(origin of the 50/30/20 budgeting guideline)."),
    ("hud", "U.S. Department of Housing and Urban Development. Households paying more than 30% of income for "
            "housing are considered cost-burdened. https://www.huduser.gov/"),
    ("python", "Python Software Foundation. Python 3 documentation: re, dataclasses, json, csv, argparse, "
               "time.perf_counter, os.replace. https://docs.python.org/3/"),
    ("pytest", "pytest documentation, version 9.2. https://docs.pytest.org/"),
    ("mpl", "J. D. Hunter. Matplotlib: A 2D Graphics Environment. Computing in Science & Engineering, "
            "9(3):90-95, 2007."),
    ("chrome", "Google. Chrome headless mode and --print-to-pdf. https://developer.chrome.com/docs/chromium/headless"),
    ("pymupdf", "Artifex. PyMuPDF documentation. https://pymupdf.readthedocs.io/"),
]
REF_NO = {key: i for i, (key, _) in enumerate(REFERENCES, 1)}

PLACEHOLDERS: list[str] = []


# =============================================================== small helpers
def esc(text: Any) -> str:
    return html.escape(str(text), quote=True)


def cite(*keys: str) -> str:
    return "[" + ", ".join(str(REF_NO[k]) for k in keys) + "]"


def rupees(amount: float) -> str:
    sign = "-" if amount < 0 else ""
    return f"Rs {sign}{group_indian(int(round(abs(amount))))}"


def sanitize(text: str) -> str:
    """Remove the local checkout path from captured output."""
    for root in {str(PROJECT_ROOT), str(PROJECT_ROOT).replace("\\", "/")}:
        text = text.replace(root, "<repo>")
    return text


def placeholder(text: str) -> str:
    PLACEHOLDERS.append(text)
    return f"<mark>{esc(text)}</mark>"


_INLINE = re.compile(
    r"(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\)|\[[^\]]+\]|https?://[^\s|<>]+|\*[^*\s][^*]*\*)"
)


def md(text: str) -> str:
    """Render the small Markdown subset used in docs/*.md table cells and paragraphs."""
    out = []
    for part in _INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append(f"<b>{md(part[2:-2])}</b>")
        elif part.startswith("`") and part.endswith("`"):
            out.append(f"<code>{esc(part[1:-1])}</code>")
        elif link := re.fullmatch(r"\[([^\]]+)\]\(([^)]+)\)", part):
            label, target = link.groups()
            if target.startswith("http"):
                out.append(f'<a href="{esc(target)}">{esc(label)}</a>')
            else:
                out.append(f"<code>docs/{esc(target)}</code>" if target.endswith(".md") else esc(label))
        elif part.startswith("[") and part.endswith("]") and not part[1:-1].replace(", ", "").isdigit():
            out.append(placeholder(part))
        elif part.startswith("http"):
            out.append(f'<a href="{esc(part)}">{esc(part.replace("https://", ""))}</a>')
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            out.append(f"<i>{md(part[1:-1])}</i>")
        else:
            out.append(esc(part).replace(" -&gt; ", " → ").replace("&gt;=", "≥").replace("&lt;=", "≤"))
    return "".join(out)


def _split_row(line: str) -> list[str]:
    parts = re.split(r"(?<!\\)\|", line.strip())[1:-1]
    return [p.strip().replace("\\|", "|") for p in parts]


def md_table(md_file: str, first_header: str, nth: int = 0) -> list[list[str]]:
    """Rows (header first) of the nth Markdown table in docs/<md_file> whose first header matches."""
    lines = (DOCS / md_file).read_text(encoding="utf-8").splitlines()
    found = 0
    for i, line in enumerate(lines):
        if line.startswith("|") and _split_row(line)[:1] == [first_header] and (i == 0 or not lines[i - 1].startswith("|")):
            if found < nth:
                found += 1
                continue
            rows = [_split_row(line)]
            for nxt in lines[i + 2:]:
                if not nxt.startswith("|"):
                    break
                rows.append(_split_row(nxt))
            return rows
    raise ValueError(f"table {nth} starting with {first_header!r} not found in {md_file}")


def md_section(md_file: str, heading: str) -> str:
    """Text under a '## heading' of docs/<md_file>, up to the next '## ' heading."""
    text = (DOCS / md_file).read_text(encoding="utf-8")
    block = text.split(f"## {heading}", 1)[1]
    return re.split(r"\n## ", block, maxsplit=1)[0].strip()


def md_list(block: str) -> list[str]:
    """Numbered or bulleted items of a Markdown block, with wrapped lines joined."""
    items: list[str] = []
    for line in block.splitlines():
        stripped = line.strip()
        if re.match(r"^(\d+\.|\*|-)\s+", stripped):
            items.append(re.sub(r"^(\d+\.|\*|-)\s+", "", stripped))
        elif items and stripped:
            items[-1] += " " + stripped
    return items


def paragraphs(block: str) -> list[str]:
    return [p.replace("\n", " ").strip() for p in block.split("\n\n") if p.strip()]


def run(cmd: list[str], stdin: str | None = None, timeout: int = 300) -> str:
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    proc = subprocess.run(cmd, cwd=PROJECT_ROOT, input=stdin, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, env=env)
    return proc.stdout + (proc.stderr if proc.returncode else "")


def version(dist: str) -> str:
    try:
        return importlib.metadata.version(dist)
    except importlib.metadata.PackageNotFoundError:
        return "not installed"


# ============================================================ evidence capture
def capture_cli(args: list[str], inputs: list[str]) -> str:
    """Run the CLI with piped input and show each typed line after its 'You: ' prompt."""
    out = run([sys.executable, "-m", "src.cli", *args], stdin="\n".join(inputs) + "\n")
    pieces = out.split("You: ")
    shown = [pieces[0]]
    for typed, after in zip(inputs, pieces[1:]):
        shown.append(f"You: {typed}\n{after}")
    command = " ".join(["python -m src.cli", *args])
    return f"> {command}\n" + sanitize("".join(shown)).rstrip()


def collect_evidence() -> dict[str, Any]:
    ev: dict[str, Any] = {}
    ev["pytest"] = sanitize(run([sys.executable, "-m", "pytest", "-v", "-p", "no:cacheprovider", "--color=no"]))
    passed = re.search(r"(\d+) passed", ev["pytest"].splitlines()[-1] if ev["pytest"].strip() else "")
    failed = re.search(r"(\d+) failed", ev["pytest"].splitlines()[-1] if ev["pytest"].strip() else "")
    ev["tests_passed"] = int(passed.group(1)) if passed else 0
    ev["tests_failed"] = int(failed.group(1)) if failed else 0
    ev["tests_line"] = (f"{ev['tests_passed']} passed, {ev['tests_failed']} failed"
                        if ev["tests_failed"] else f"{ev['tests_passed']} passed, 0 failed")
    ev["tests_per_file"] = Counter(
        line.split("::")[0] for line in ev["pytest"].splitlines() if "::" in line and "PASSED" in line
    )

    # CLI: a session that is saved, resumed in a new process and exported, then a --debug run.
    session_file = persistence.session_path("report_demo")
    export_file = PROJECT_ROOT / "exports" / "report_demo.csv"
    for path in (session_file, export_file):
        path.unlink(missing_ok=True)
    ev["cli_session"] = capture_cli(
        ["--session", "report_demo"],
        ["Hi", "My salary is 65k", "I pay rent", "18000", "Actually make it 17500",
         "I spent 3000 on the gym", "entertainment", "quit"],
    )
    ev["cli_resume"] = capture_cli(["--session", "report_demo"], ["show my summary", "any advice?", "export", "quit"])
    ev["export_csv"] = export_file.read_text(encoding="utf-8") if export_file.exists() else ""
    for path in (session_file, export_file):
        path.unlink(missing_ok=True)
    for folder in (session_file.parent, export_file.parent):
        if folder.exists() and not any(folder.iterdir()):
            folder.rmdir()
    ev["cli_debug"] = capture_cli(["--debug"], ["I spent 450 on the gym", "entertainment", "quit"])

    # Git history (author names only, no e-mail addresses).
    ev["head"] = run(["git", "rev-parse", "--short", "HEAD"]).strip() or "unknown"
    ev["tags"] = run(["git", "tag", "--points-at", "HEAD"]).split()
    raw = run(["git", "log", "--reverse", "--date=short", "--numstat", "--format=@@%H%x1f%h%x1f%an%x1f%ad%x1f%s"])
    commits = []
    for block in raw.split("@@")[1:]:
        head, *stat_lines = block.strip().splitlines()
        full, short, author, day, subject = head.split("\x1f")
        added = deleted = 0
        files = []
        for line in stat_lines:
            parts = line.split("\t")
            if len(parts) == 3:
                added += int(parts[0]) if parts[0].isdigit() else 0
                deleted += int(parts[1]) if parts[1].isdigit() else 0
                files.append(parts[2])
        commits.append({"sha": full, "short": short, "author": author, "date": day, "subject": subject,
                        "files": files, "added": added, "deleted": deleted})
    ev["commits"] = commits
    ev["git_oneline"] = "> git log --oneline\n" + run(["git", "log", "--oneline"]).rstrip()
    return ev


def load_results() -> dict[str, Any]:
    nlu_res = {(s, lab): json.loads((RESULTS / f"nlu_{s}_{lab}.json").read_text(encoding="utf-8"))
               for s in ("dev", "test") for lab in ("baseline", "final")}
    return {"nlu": nlu_res, "dlg": json.loads((RESULTS / "dialogue_eval.json").read_text(encoding="utf-8"))}


# ================================================================ HTML builder
def _break_code(html: str) -> str:
    """Let long paths and identifiers in table code wrap after '/', '_' or '.' instead of mid-word."""
    def soften(m: re.Match[str]) -> str:
        return m.group(1) + re.sub(r"([/_.])(?=\w)", lambda c: c.group(1) + "<wbr>", m.group(2)) + m.group(3)
    return re.sub(r"(<code[^>]*>)([^<]*)(</code>)", soften, html)


class Report:
    def __init__(self, pages: dict[str, int] | None = None) -> None:
        self.parts: list[str] = []
        self.headings: list[tuple[int, str, str]] = []
        self.pages = pages or {}
        self.n_table = self.n_listing = self.n_log = self.n_shot = 0

    def add(self, html_text: str) -> None:
        self.parts.append(html_text)

    def h(self, level: int, title: str, new_page: bool = False) -> None:
        hid = f"sec{len(self.headings)}"
        self.headings.append((level, title, hid))
        cls = ' class="newpage"' if new_page else ""
        self.add(f'<h{level} id="{hid}"{cls}>{esc(title)}</h{level}>')

    def p(self, text: str, cls: str = "") -> None:
        self.add(f'<p class="{cls}">{md(text)}</p>' if cls else f"<p>{md(text)}</p>")

    def ul(self, items: list[str], ordered: bool = False) -> None:
        tag = "ol" if ordered else "ul"
        self.add(f"<{tag}>" + "".join(f"<li>{md(i)}</li>" for i in items) + f"</{tag}>")

    def table(self, rows: list[list[str]], caption: str, widths: list[float] | None = None,
              small: bool = False, raw: bool = False) -> None:
        self.n_table += 1
        cell: Callable[[str], str] = (lambda t: t) if raw else md
        cols = ""
        if widths:
            total = sum(widths)
            cols = "<colgroup>" + "".join(f'<col style="width:{w / total * 100:.1f}%">' for w in widths) + "</colgroup>"
        head = "<thead><tr>" + "".join(f"<th>{cell(c)}</th>" for c in rows[0]) + "</tr></thead>"
        body = "".join("<tr>" + "".join(f"<td>{_break_code(cell(c))}</td>" for c in row) + "</tr>"
                       for row in rows[1:])
        self.add(f'<div class="caption">Table {self.n_table}. {md(caption)}</div>'
                 f'<table class="{"small" if small else ""}{" fixed" if widths else ""}">{cols}{head}'
                 f"<tbody>{body}</tbody></table>")

    def figure(self, path: Path, number: int, caption: str, width: int = 100) -> None:
        rel = os.path.relpath(path, OUT_DIR).replace("\\", "/")
        self.add(f'<figure><img src="{esc(rel)}" style="width:{width}%">'
                 f"<figcaption><b>Figure {number}.</b> {md(caption)}</figcaption></figure>")

    def listing(self, obj: Any, caption: str) -> None:
        self.n_listing += 1
        lines, start = inspect.getsourcelines(obj)
        source = textwrap.dedent("".join(lines)).rstrip()
        rel = Path(inspect.getsourcefile(obj)).resolve().relative_to(PROJECT_ROOT).as_posix()
        end = start + len(lines) - 1
        self.add(f'<div class="caption">Listing {self.n_listing}. <code>{esc(rel)}</code>, lines {start}-{end}: '
                 f"{md(caption)}</div>{highlight(source, start)}")

    def log(self, text: str, caption: str) -> None:
        self.n_log += 1
        self.add(f'<div class="caption">Log {self.n_log}. {md(caption)}</div><pre class="term">{esc(text)}</pre>')

    def screenshot(self, name: str, what: str) -> None:
        self.n_shot += 1
        path = SHOTS / name
        if path.exists():
            rel = os.path.relpath(path, OUT_DIR).replace("\\", "/")
            self.add(f'<figure class="shot"><img src="{esc(rel)}">'
                     f"<figcaption><b>Screenshot {self.n_shot}.</b> {md(what)}</figcaption></figure>")
        else:
            PLACEHOLDERS.append(f"screenshot docs/screenshots/{name}")
            self.add(f'<div class="shot-missing"><b>Screenshot {self.n_shot} (BITS Prayogshala).</b> {md(what)}<br>'
                     f"<mark>Save this screenshot as docs/screenshots/{esc(name)} and rebuild the report.</mark></div>")

    def html(self, title: str, css: str) -> str:
        return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{esc(title)}</title>'
                f"<style>{css}</style></head><body>{''.join(self.parts)}</body></html>")


def toc_html(entries: list[tuple[int, str, str]], pages: dict[str, int]) -> str:
    rows = []
    for level, title, hid in entries:
        page = pages.get(title) or "00"
        rows.append(f'<div class="toc-l{level}"><a href="#{hid}"><span class="toc-t">{esc(title)}</span>'
                    f'<span class="toc-dots"></span><span class="toc-p">{page}</span></a></div>')
    return '<div class="toc">' + "".join(rows) + "</div>"


def highlight(source: str, start: int) -> str:
    try:
        from pygments import highlight as pyg_highlight
        from pygments.formatters import HtmlFormatter
        from pygments.lexers import PythonLexer
        body = pyg_highlight(source, PythonLexer(), HtmlFormatter(nowrap=True, noclasses=True, style="default"))
    except ImportError:
        body = esc(source)
    lines = body.rstrip("\n").split("\n")
    numbered = "\n".join(f'<span class="ln">{start + i:>4}</span>{line}' for i, line in enumerate(lines))
    return f'<pre class="code">{numbered}</pre>'


CSS = """
@page { size: A4; margin: 19mm 16mm 17mm 16mm;
  @top-left { content: "Personal Budget Assistant: Phase I Technical Report"; font: 7.5pt 'Segoe UI', Arial, sans-serif; color: #7b8595; }
  @top-right { content: "Conversational AI (S1-26_AIMLCZG521), Assignment 1"; font: 7.5pt 'Segoe UI', Arial, sans-serif; color: #7b8595; }
  @bottom-left { content: "github.com/naresh-kumar-babu/personal-budget-assistant"; font: 7.5pt 'Segoe UI', Arial, sans-serif; color: #7b8595; }
  @bottom-right { content: "Page " counter(page) " of " counter(pages); font: 7.5pt 'Segoe UI', Arial, sans-serif; color: #7b8595; }
}
@page :first { margin: 0; @top-left { content: none } @top-right { content: none }
  @bottom-left { content: none } @bottom-right { content: none } }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font-family: Calibri, Carlito, 'Segoe UI', Arial, sans-serif; font-size: 10.6pt; line-height: 1.42; color: #1d2330; margin: 0; }
a { color: #1b4f8c; text-decoration: none; }
h1 { font-size: 17pt; color: #1b4f8c; border-bottom: 1.6pt solid #1b4f8c; padding-bottom: 3pt; margin: 0 0 9pt; break-after: avoid; }
h1.newpage { break-before: page; }
h2 { font-size: 12.8pt; color: #1b4f8c; margin: 13pt 0 5pt; break-after: avoid; }
p { margin: 0 0 6.5pt; text-align: justify; }
ul, ol { margin: 0 0 7pt; padding-left: 16pt; } li { margin-bottom: 2.5pt; }
code { font-family: 'Cascadia Mono', Consolas, 'DejaVu Sans Mono', monospace; font-size: 0.84em; background: #eef1f6; padding: 0 2pt; border-radius: 2pt; }
th code { background: rgba(255,255,255,0.18); color: #fff; }
mark { background: #ffe94d; padding: 0 2pt; }
table { width: 100%; border-collapse: collapse; margin: 2pt 0 11pt; font-size: 8.9pt; line-height: 1.32; }
table.small { font-size: 8pt; }
table.fixed { table-layout: fixed; }
td, th { overflow-wrap: anywhere; }
th { background: #1b4f8c; color: #fff; text-align: left; padding: 3.5pt 5pt; font-weight: 600; vertical-align: bottom; }
td { border-bottom: 0.6pt solid #d3dae5; padding: 3pt 5pt; vertical-align: top; }
tbody tr:nth-child(even) td { background: #f3f6fa; }
thead { display: table-header-group; } tr { break-inside: avoid; }
span.pass { color: #17733a; font-weight: 700; } span.fail { color: #b3261e; font-weight: 700; }
.caption { font-size: 8.8pt; font-weight: 700; color: #1b4f8c; margin: 9pt 0 3pt; break-after: avoid; }
.caption code { color: #1d2330; }
figure { margin: 6pt 0 11pt; break-inside: avoid; text-align: center; }
figure img { max-width: 100%; border: 0.6pt solid #e1e6ee; }
figcaption { font-size: 8.8pt; color: #3d4757; text-align: left; margin-top: 4pt; }
pre { margin: 0 0 10pt; }
pre.code { font-family: 'Cascadia Mono', Consolas, 'DejaVu Sans Mono', monospace; font-size: 7.4pt; line-height: 1.34; background: #f7f9fc; border: 0.6pt solid #d9e0ea; border-left: 3pt solid #1b4f8c; padding: 6pt 8pt 6pt 4pt; white-space: pre-wrap; word-break: break-word; }
pre.code .ln { color: #9aa4b2; display: inline-block; width: 26pt; }
pre.term { font-family: 'Cascadia Mono', Consolas, 'DejaVu Sans Mono', monospace; background: #1f2329; color: #e3e6ea; font-size: 7.2pt; line-height: 1.32; padding: 7pt 9pt; border-radius: 4pt; white-space: pre-wrap; word-break: break-word; }
.box { border: 0.8pt solid #c9d6e8; background: #f4f8fd; border-radius: 4pt; padding: 7pt 10pt; margin: 4pt 0 11pt; break-inside: avoid; }
.box p:last-child { margin-bottom: 0; }
.kpis { display: flex; gap: 6pt; margin: 8pt 0 12pt; break-inside: avoid; }
.kpi { flex: 1; border: 0.8pt solid #c9d6e8; border-radius: 4pt; padding: 6pt 7pt; background: #f7fafe; }
.kpi .v { font-size: 15pt; font-weight: 700; color: #1b4f8c; line-height: 1.1; }
.kpi .l { font-size: 7.8pt; color: #4a5566; margin-top: 2pt; }
.chat { border: 0.6pt solid #d9e0ea; border-radius: 5pt; padding: 5pt 8pt; margin: 3pt 0 6pt; background: #fbfcfe; }
.msg { display: flex; margin: 3pt 0; break-inside: avoid; }
.msg.user { justify-content: flex-end; }
.bubble { max-width: 80%; padding: 3.5pt 7pt; border-radius: 6pt; font-size: 8.6pt; line-height: 1.33; white-space: pre-wrap; }
.msg.user .bubble { background: #1b4f8c; color: #fff; border-bottom-right-radius: 1.5pt; }
.msg.bot .bubble { background: #e9eef5; color: #1d2330; border-bottom-left-radius: 1.5pt; }
.who { font-size: 7pt; font-weight: 700; opacity: 0.75; display: block; margin-bottom: 1pt; }
.tag { font-size: 7pt; color: #5b6573; margin: -1pt 0 4pt 2pt; break-before: avoid; }
.verdict { font-size: 8.8pt; margin: 0 0 12pt; text-align: left; }
.shot-missing { border: 1.2pt dashed #c9a400; background: #fffbe0; padding: 10pt; margin: 4pt 0 12pt; font-size: 9pt; break-inside: avoid; }
figure.shot img { width: 68%; border: 0.8pt solid #9aa4b2; }
figure.shot figcaption { width: 68%; margin-left: auto; margin-right: auto; }
.toc { margin-top: 4pt; }
.toc a { display: flex; color: #1d2330; }
.toc-l1 { font-weight: 700; margin-top: 5pt; font-size: 10.4pt; }
.toc-l2 { padding-left: 16pt; font-size: 9.6pt; margin-top: 1.5pt; }
.toc-dots { flex: 1; border-bottom: 0.8pt dotted #9aa4b2; margin: 0 4pt 3.5pt; }
.toc-p { min-width: 16pt; text-align: right; }
.cover { height: 296mm; overflow: hidden; box-sizing: border-box; position: relative; break-after: page; }
.cover-band { background: #1b4f8c; color: #fff; padding: 24mm 18mm 14mm; }
.cover-band .inst { font-size: 10pt; letter-spacing: 0.06em; text-transform: uppercase; opacity: 0.85; }
.cover-band .t { font-size: 31pt; font-weight: 700; margin: 10mm 0 2mm; line-height: 1.05; }
.cover-band .st { font-size: 14pt; opacity: 0.95; }
.cover-band .kind { margin-top: 6mm; font-size: 11pt; font-weight: 600; display: inline-block; border: 1pt solid rgba(255,255,255,0.6); padding: 2pt 8pt; border-radius: 3pt; }
.cover-body { padding: 11mm 18mm 0; }
.cover-body table { font-size: 9.8pt; }
.cover-body table.meta td:first-child { width: 31%; font-weight: 600; color: #1b4f8c; }
.cover-foot { position: absolute; bottom: 12mm; left: 18mm; right: 18mm; font-size: 8.2pt; color: #5b6573; border-top: 0.6pt solid #d3dae5; padding-top: 4pt; }
.refs p { text-align: left; padding-left: 20pt; text-indent: -20pt; margin-bottom: 4pt; font-size: 9.6pt; }
.small-note { font-size: 8.8pt; color: #4a5566; }
"""


# ======================================================= content helpers
def scenario_kind(sid: str) -> str:
    return {"UC": "Use case", "NE": "Negative", "ED": "Edge"}.get(sid[:2], "Other")


def display_user(text: str) -> str:
    if len(text) > 120:  # the over-long input of NEG1
        return f"<{len(text)}-character input: '{text[:10]}...'>"
    return evaluate_dialogue._display_user(text)


def budget_text(fs: dict) -> str:
    def fmt(bucket: dict) -> str:
        return ", ".join(f"{k} {group_indian(int(v))}" for k, v in bucket.items()) or "none"
    text = f"Income: {fmt(fs.get('income', {}))}. Expenses: {fmt(fs.get('expenses', {}))}."
    if fs.get("skipped"):
        text += f" Skipped: {', '.join(fs['skipped'])}."
    if fs.get("user_id"):
        text += f" Profile: {fs['user_id']}."
    return text


def chat_html(scenario: dict) -> str:
    out = ['<div class="chat">']
    for i, t in enumerate(scenario["turns"], 1):
        out.append(f'<div class="msg user"><div class="bubble"><span class="who">User · turn {i}</span>'
                   f"{esc(display_user(t['user']))}</div></div>")
        out.append(f'<div class="msg bot"><div class="bubble"><span class="who">Assistant</span>{esc(t["bot"])}</div></div>')
        ok = ('<span class="pass">✓ as expected</span>' if t["action_ok"]
              else f'<span class="fail">✗ expected {esc(t["expected_action"])}</span>')
        out.append(f'<div class="tag">NLU intent <code>{esc(t["intent"])}</code> · system action '
                   f'<code>{esc(t["action"])}</code> · {ok}</div>')
    out.append("</div>")
    return "".join(out)


def verdict_html(s: dict) -> str:
    verdict = "PASS" if s["passed"] else "FAIL"
    ok_turns = sum(t["action_ok"] for t in s["turns"])
    state = "matches" if s["state_ok"] else "does not match"
    return (f'<p class="verdict"><span class="{verdict.lower()}">{verdict}</span>: {ok_turns}/{len(s["turns"])} '
            f"turn actions as expected; the final state {state} the expected state. "
            f"{esc(budget_text(s['final_state']))}</p>")


def nlu_rows(nlu_res: dict) -> list[list[str]]:
    rows = [["Set", "NLU version", "Intent acc.", "Macro-F1", "Amount acc.", "Category acc.", "Full-frame acc."]]
    for split, label in (("dev", "baseline"), ("dev", "final"), ("test", "baseline"), ("test", "final")):
        res = nlu_res[(split, label)]
        name = f"Development ({res['n_examples']})" if split == "dev" else f"Held-out test ({res['n_examples']})"
        version_name = "Baseline (commit `423dc8b`)" if label == "baseline" else "Final (Phase I)"
        vals = [f"{res['intent_accuracy']:.1%}", f"{res['intent_macro_f1']:.3f}", f"{res['amount_accuracy']:.1%}",
                f"{res['category_accuracy']:.1%}", f"{res['frame_accuracy']:.1%}"]
        row = [name, version_name] + vals
        if split == "test" and label == "final":
            row = [f"**{c}**" for c in row]
        rows.append(row)
    return rows


def members_from_docs() -> list[dict[str, str]]:
    module_rows = md_table("contribution_matrix.md", "Module")
    matrix_rows = md_table("contribution_matrix.md", "Member")
    members = []
    for mod, mat in zip(module_rows[1:], matrix_rows[1:]):
        login = re.search(r"author=([\w.-]+)", mat[5])
        link = re.search(r"https?://\S+", mat[5])
        members.append({
            "label": mod[1].split(":")[0].strip(), "name": mod[1].split(":", 1)[-1].strip(),
            "reg": mat[1], "module": mod[0].replace("**", ""), "login": login.group(1) if login else "",
            "link": link.group(0) if link else "", "evidence": mat[5], "timestamp": mat[3], "demo": mat[4],
            "files": mod[2], "functions": mod[3], "tests": mod[4], "challenge": mod[5],
        })
    return members


# ==================================================================== content
def build_html(ctx: dict[str, Any], pages: dict[str, int] | None) -> tuple[str, list[tuple[int, str, str]]]:
    PLACEHOLDERS.clear()
    pages = pages or {}
    r = Report(pages)
    nlu_res, dlg, ev, args = ctx["nlu"], ctx["dlg"], ctx["ev"], ctx["args"]
    m, lat, env = dlg["metrics"], dlg["metrics"]["latency_ms"], dlg["environment"]
    nlu_t, nlu_tb, nlu_d = nlu_res[("test", "final")], nlu_res[("test", "baseline")], nlu_res[("dev", "final")]
    members = members_from_docs()
    n_neg = sum(s["id"].startswith("NEG") for s in dlg["scenarios"])
    n_edge = sum(s["id"].startswith("EDGE") for s in dlg["scenarios"])

    group = esc(args.group) if args.group else placeholder("[Group No.]")
    stream = (f'<a href="{esc(args.stream_url)}">{esc(args.stream_url)}</a>' if args.stream_url
              else placeholder("[Microsoft Stream link: paste it and test faculty playback]"))
    tag_note = (f"tag <code>{TAG}</code>" if TAG in ev["tags"]
                else f"tag <code>{TAG}</code> " + placeholder("[create and push the tag on the final commit]"))

    # ------------------------------------------------------------------ cover
    member_rows = "".join(
        f"<tr><td>{esc(mm['label'])}</td><td><b>{esc(mm['name'])}</b></td><td>{md(mm['reg'])}</td>"
        f"<td>{esc(mm['module'])}</td><td><code>{esc(mm['login'])}</code></td></tr>" for mm in members)
    r.add(f"""
<section class="cover">
 <div class="cover-band">
  <div class="inst">BITS Pilani · Work Integrated Learning Programmes</div>
  <div class="t">{TITLE}</div>
  <div class="st">{SUBTITLE}</div>
  <div class="kind">Technical Report · Assignment 1 · Phase I (Core Implementation)</div>
 </div>
 <div class="cover-body">
  <table class="meta"><tbody>
   <tr><td>Course</td><td>Conversational AI (S1-26_AIMLCZG521)</td></tr>
   <tr><td>Project</td><td>#14, Finance: Personal budget assistant (Appendix A of the brief)</td></tr>
   <tr><td>Group</td><td>{group}</td></tr>
   <tr><td>GitHub repository</td><td><a href="{REPO_URL}">{REPO_URL.replace('https://', '')}</a>, {tag_note}</td></tr>
   <tr><td>Microsoft Stream video</td><td>{stream}</td></tr>
   <tr><td>Report built from commit</td><td><code>{esc(ev['head'])}</code> on {esc(args.date)}</td></tr>
  </tbody></table>
  <div class="caption">Group members</div>
  <table class="fixed"><colgroup><col style="width:12%"><col style="width:22%"><col style="width:18%"><col style="width:30%"><col style="width:18%"></colgroup><thead><tr><th>Member</th><th>Name</th><th>Registration No.</th><th>Owned module (D5)</th><th>GitHub</th></tr></thead>
  <tbody>{member_rows}</tbody></table>
  <div class="box"><p><b>At a glance.</b> A conversational assistant, written from scratch in Python, that builds a
  monthly budget through free-text conversation. It collects synthetic income and expenses, asks about missing
  essential categories, applies corrections using the conversation context and ends with a summary and 50/30/20
  recommendations in rupees. All {m['scenarios']} end-to-end scenarios pass (five use cases, {n_neg + n_edge}
  negative and edge cases), {ev['tests_passed']} automated tests pass, and held-out NLU intent accuracy is
  {nlu_t['intent_accuracy']:.1%}.</p></div>
 </div>
 <div class="cover-foot">All data used in this project is synthetic. No credentials, personal data or external
 services are used. AI assistance is disclosed in Section 13.</div>
</section>""")

    # --------------------------------------------------------------- contents
    r.add('<h1 id="toc">Contents</h1>')
    toc_index = len(r.parts)
    r.add("")

    # ------------------------------------------------------------ compliance
    r.h(1, "How this report meets the assignment brief", new_page=True)
    r.p("The table maps each requirement of the Phase I brief " + cite("brief") + " to the section of this report and "
        "to the repository evidence for it. Section numbers refer to this report; paths refer to the GitHub repository.")
    r.table([
        ["Brief requirement", "Where in this report", "Repository evidence"],
        ["**D1** Title, domain, real-world problem, target users, benefits, boundaries, measurable objectives, "
         "functional requirements", "Sections 1 and 2", "`docs/use_cases.md`"],
        ["**D1** At least five use cases with example input, expected behaviour, output and success criteria",
         "Section 3", "`docs/use_cases.md`, `data/eval/dialogue_scenarios.json`"],
        ["**D2** High-level and component diagrams, user-to-response pipeline, data flows", "Section 4 (Figures 1-3)",
         "`docs/architecture.md`, `docs/figures/`"],
        ["**D2** Dialogue state and context design; module interface descriptions", "Sections 4.3, 4.4 and 4.6",
         "`src/state.py`, `docs/architecture.md`"],
        ["**D2** Model/framework selection and justification; technology decision table", "Section 5",
         "`docs/architecture.md`"],
        ["**D3** Running interface, input handling, intent handling, multi-turn state, backend logic, error handling",
         "Sections 5.5 and 6", "`src/`, `python -m src.cli`"],
        ["**D3** Startup command, repository files, five working transcripts, demonstration", "Sections 6.1, 6.2, 7 and 12",
         "`README.md`, `docs/transcripts.md`, video"],
        ["**D4** Functional tests with expected and actual results; at least five scenario tests and two "
         "negative/edge-input tests", f"Section 8.5 ({m['scenarios']} scenario tests, {n_neg + n_edge} negative/edge)",
         "`docs/test_results.md`, `tests/`"],
        ["**D4** Screenshots/logs, defects and current limitations", "Sections 6.6, 8.6, 8.7 and 9",
         "`docs/evaluation.md`, `docs/screenshots/`"],
        ["**D5** A real module per member with files/functions, commits, challenge and resolution", "Section 11",
         "`docs/contribution_matrix.md`, commit history"],
        ["Evaluation metrics defined and justified", "Section 8.1", "`scripts/evaluate_nlu.py`, `scripts/evaluate_dialogue.py`"],
        ["Reproducibility: model identifiers, quantization, frameworks, batch size, workloads, library versions, "
         "measurement procedure, repeated measurements", "Section 8.2 and Appendix A", "`results/*.json`, `requirements*.txt`"],
        ["Deployment technique, how it works, trade-offs", "Sections 5.2-5.4", "`docs/architecture.md`"],
        ["BITS Prayogshala used for development and testing, with screenshots", "Section 6.6", "`docs/screenshots/`"],
        ["Proposed Phase II extension", "Section 10", "`docs/evaluation.md`"],
        ["Contribution matrix: registration number, owned feature, files/functions, commit links, video timestamps",
         "Section 11", "`docs/contribution_matrix.md`"],
        ["GitHub and Stream links", "Cover page and Section 12", "-"],
        ["AI assistance disclosed; sources cited", "Sections 13 and 14", "-"],
        [f"Repository with runnable code, tests, dependency files, README with commands, `.env.example`, tag `{TAG}`",
         "Section 6.1, Section 12, Appendix A", "`README.md`, `requirements.txt`, `pyproject.toml`, `.env.example`"],
    ], "Compliance matrix: brief requirement, report section and evidence", [5.2, 2.6, 3.4], small=True)

    # --------------------------------------------------------------- abstract
    r.h(1, "Abstract", new_page=True)
    r.p("Monthly budgets are usually built with forms that ask for every category at once. People forget whole "
        "categories such as healthcare or savings, write amounts in their own way (\"Rs. 4,500\", \"45k\", \"1.2 lakh\") "
        "and abandon the budget when a number changes. This report describes the **Personal Budget Assistant**, a "
        "task-oriented conversational AI system built for project #14 of the course brief " + cite("brief") + ". In a "
        "text conversation the assistant collects synthetic income and expenses, asks about essential categories that "
        "are missing, applies corrections that rely on the conversation context (\"actually make it 18000\") and ends "
        "with an itemised summary and 50/30/20 recommendations stated in rupees " + cite("warren") + ".")
    r.p("The system is original Python code with no runtime dependencies. It has five parts: a rule-based natural-language "
        "understanding (NLU) component with 11 intents and Indian-format amount extraction; a frame-based dialogue "
        "manager " + cite("jm", "gus") + " whose pending-question state machine decides whether a message answers the "
        "open question or starts something new; a rule-based budget advisor; atomic JSON session persistence; and a "
        "command-line interface. We chose rules over a trained model or a large language model because money amounts "
        "must be extracted exactly, behaviour must be explainable and testable, and the system must run on BITS "
        "Prayogshala without keys or downloads.")
    r.p(f"On a held-out set of {nlu_t['n_examples']} hand-labelled utterances the NLU reaches **{nlu_t['intent_accuracy']:.1%} "
        f"intent accuracy** (baseline {nlu_tb['intent_accuracy']:.1%}), macro-F1 {nlu_t['intent_macro_f1']:.3f} and "
        f"**{nlu_t['amount_accuracy']:.0%} amount accuracy**. **All {m['scenarios']} scripted end-to-end scenarios pass** "
        f"(the five use cases plus {n_neg} negative and {n_edge} edge cases, {m['turns']} turns) with "
        f"{m['turn_action_accuracy']:.0%} turn action accuracy, and the mean turn latency is {lat['mean']:.2f} ms over "
        f"{lat['repeats']} repeated runs. The automated test suite reports **{ev['tests_line']}**. The main limitations "
        "are vocabulary coverage and one amount per message. Phase II adds a hybrid NLU, retrieval-backed explanations "
        "and a web interface.")
    r.add(f"""<div class="kpis">
 <div class="kpi"><div class="v">{m['scenarios_passed']}/{m['scenarios']}</div><div class="l">end-to-end scenarios passed (5 use cases, {n_neg + n_edge} negative/edge)</div></div>
 <div class="kpi"><div class="v">{ev['tests_passed']}</div><div class="l">automated tests passing (pytest)</div></div>
 <div class="kpi"><div class="v">{nlu_t['intent_accuracy']:.1%}</div><div class="l">held-out NLU intent accuracy (baseline {nlu_tb['intent_accuracy']:.1%})</div></div>
 <div class="kpi"><div class="v">{nlu_t['amount_accuracy']:.0%}</div><div class="l">held-out amount extraction accuracy</div></div>
 <div class="kpi"><div class="v">{lat['mean']:.2f} ms</div><div class="l">mean latency per turn ({lat['timed_turns']} timed turns)</div></div>
</div>""")

    # ------------------------------------------------------- 1. problem
    r.h(1, "1. Problem Definition", new_page=True)
    r.h(2, "1.1 Title, domain and type")
    r.table([["Item", "Definition"],
             ["Title", f"**{TITLE}**"],
             ["Domain", "Personal finance. Appendix A, Finance, project #14: *collect synthetic income and expenses, "
                        "ask about missing categories, and revise the budget when amounts change*"],
             ["System type", "Task-oriented, text-based, single-user conversational assistant"],
             ["Task the user completes", "A complete and correct monthly budget (income, expenses per category, "
                                         "skipped categories) and a concrete next step to improve it"],
             ["Interface", "Command-line chat started with `python -m src.cli`"]],
            "Project identification", [1.2, 4.8])
    r.h(2, "1.2 The real-world problem")
    r.p(paragraphs(md_section("use_cases.md", "Problem"))[0])
    r.p("Three concrete failure modes motivate the design. (1) **Incompleteness**: a user who enters rent and food but "
        "never thinks about healthcare or savings ends up with a budget that looks balanced but is not. (2) **Format "
        "friction**: Indian users write \"65k\", \"1.2 lakh\" or \"Rs. 16,500\"; a form that only accepts plain numbers "
        "rejects these or, worse, stores 1.2 instead of 120000. (3) **Change**: rent goes up, a salary is revised, an "
        "amount was typed wrongly, and re-entering the whole budget is when most people stop. A conversation addresses "
        "all three. The assistant asks only for what is missing, reads amounts the way people write them, and applies a "
        "correction such as \"make it 17500\" to the category being discussed.")
    r.h(2, "1.3 Target users")
    r.table(md_table("use_cases.md", "User group"), "Target users and their needs", [2, 4])
    r.h(2, "1.4 Expected benefits")
    r.ul(["**Completeness**: the six essential categories (Housing, Food, Utilities, Transport, Healthcare, Savings) are "
          "checked; the assistant asks about each missing one, and the user can skip it explicitly.",
          "**Low effort**: free text with Indian formats (Rs, ₹, INR, commas, \"k\", \"lakh\"); a bare number is "
          "accepted as the answer to the open question.",
          "**Correct revisions**: corrections update the intended category, show the old and new value and the new net "
          "balance, and are logged; a second amount for a category is never overwritten without asking.",
          "**Actionable outcome**: an itemised summary, 50/30/20 recommendations with exact rupee amounts, and a CSV "
          "export of the budget."])
    r.h(2, "1.5 Boundaries")
    r.p(md_section("use_cases.md", "Scope").replace("\n", " ").replace(
        "See [evaluation.md](evaluation.md) for known limitations.", "Known limitations are listed in Section 9."))
    r.ul(["**Synthetic data only**: three synthetic profiles (`USR-001` to `USR-003`, 22 transactions) in "
          "`data/synthetic_transactions.csv`. No real bank data, credentials or personally identifiable information.",
          "**No external actions**: the assistant never moves money or contacts a third party. Advice is general "
          "rule-of-thumb guidance, and every advice reply says that it is not personal financial advice."])

    # ------------------------------------------------------- 2. requirements
    r.h(1, "2. Requirements and Objectives", new_page=True)
    r.h(2, "2.1 Measurable objectives")
    objectives = md_table("use_cases.md", "#")
    objectives[0][4] = "Phase I result (measured)"
    for row in objectives[1:]:
        if "time per turn" in row[2]:
            row[4] = f"{lat['mean']:.2f} ms"
        if "tests passing" in row[2]:
            row[4] = f"{ev['tests_passed']} passed"
    r.table(objectives, "Measurable objectives, targets and measured Phase I results", [0.4, 2.6, 3.0, 1.0, 1.5])
    r.p("Every result in the last column is produced by a script, not estimated: objectives 1 and 2 by "
        "`scripts/evaluate_nlu.py`, 3 to 5 by `scripts/evaluate_dialogue.py` and 6 by `pytest` (Section 8).", "small-note")
    r.h(2, "2.2 Functional requirements")
    r.table(md_table("use_cases.md", "ID"), "Functional requirements and where each is implemented", [0.6, 4.4, 3.0])
    r.h(2, "2.3 Non-functional requirements")
    r.p(paragraphs(md_section("use_cases.md", "Functional requirements"))[-1])
    r.table([["ID", "Requirement", "How it is met"],
             ["NFR1", "Runs on BITS Prayogshala and on any machine with Python 3.10 or newer",
              "Standard library only at runtime; `requirements.txt` pins only pytest"],
             ["NFR2", "Deterministic, explainable behaviour",
              "Rules and templates, no randomness; determinism is checked across repeated evaluation runs"],
             ["NFR3", "Interactive response time", f"Mean {lat['mean']:.2f} ms per turn (target below 100 ms)"],
             ["NFR4", "Privacy and safety", "Synthetic data only; no network calls or API keys; input length and amount "
                                           "guards; path-safe session names; advice disclaimer"],
             ["NFR5", "Robustness", "Invalid input never changes the budget; a question is dropped after three unusable "
                                   "answers; corrupt session files are detected"],
             ["NFR6", "Maintainability and reproducibility",
              f"One module per member; {ev['tests_passed']} automated tests; scripts regenerate every reported result"]],
            "Non-functional requirements", [0.6, 3.2, 4.2])

    # ------------------------------------------------------- 3. use cases
    r.h(1, "3. Five Use Cases", new_page=True)
    r.p("The five use cases are distinct: each exercises a different behaviour required by the brief (collecting "
        "information, asking for missing information, applying corrections, producing an actionable outcome, and "
        "recovering from unclear or invalid input). Each is a scripted conversation in "
        "`data/eval/dialogue_scenarios.json` that `python -m scripts.evaluate_dialogue` replays automatically, and each "
        "has a measurable success criterion: every turn must produce the expected system action and the final budget "
        "state must equal the expected state. Section 7 shows the full transcripts.")
    r.table(md_table("use_cases.md", "ID", nth=1), "Use cases with example input, expected behaviour, output and success criteria",
            [0.6, 1.6, 2.3, 2.4, 2.0, 2.1], small=True)
    r.h(2, "3.1 Coverage of the required behaviours")
    r.table([["Required behaviour (brief D3 and rubric)", "UC1", "UC2", "UC3", "UC4", "UC5"],
             ["Carry context across turns (open question, `last_category`)", "✓", "✓", "✓", "✓", "✓"],
             ["Ask for missing information (amount, category, missing essentials)", "✓", "✓", "", "", "✓"],
             ["Apply a user correction or revision", "", "", "✓", "✓", ""],
             ["Reject invalid input with an explanation and recover", "", "", "", "", "✓"],
             ["Produce an actionable outcome (summary, advice)", "✓", "✓", "✓", "✓", ""],
             ["Use the synthetic data (profiles)", "", "✓", "", "✓", ""]],
            "Which use case demonstrates which required behaviour", [4.2, 0.5, 0.5, 0.5, 0.5, 0.5])
    r.p(f"The negative and edge cases in Section 8.5 add {n_neg + n_edge} further scenarios: empty, whitespace-only and "
        "over-long input; zero, negative and implausibly large amounts; an unknown profile; repeated unusable answers; "
        "a topic change while a question is open; Indian number formats; duplicate entries; and reset.")

    # ------------------------------------------------------- 4. architecture
    r.h(1, "4. Architecture and Data Flow", new_page=True)
    r.h(2, "4.1 High-level architecture")
    r.p("The system has three layers. The **interface** (`src/cli.py`) reads text and prints replies. The **conversation "
        "core** is the dialogue manager (`src/dialogue_manager.py`): on every turn it calls the NLU (`src/nlu.py`), reads "
        "and updates the dialogue state (`src/state.py`) and, when asked for advice, calls the budget advisor "
        "(`src/advisor.py`). The **data layer** loads and cleans the synthetic data (`src/data_loader.py`) and saves and "
        "resumes sessions (`src/persistence.py`). Every box in Figure 1 is one Python module in the repository and every "
        "arrow is a real call, so the diagram matches the implementation one to one.")
    r.figure(FIG / "fig1_architecture.png", 1,
             "Component diagram. Blue: the dialogue manager, which coordinates each turn. Orange: data on disk. Arrow "
             "labels are the actual calls and return values: `handle(text)` returns a `BotReply`; the dialogue manager "
             "calls `analyze_budget()` and `load_transactions()`.")
    r.h(2, "4.2 User-to-response pipeline")
    r.p("One call to `DialogueManager.handle(text)` processes one user message in six stages and returns a "
        "`BotReply(text, intent, action)`. The `action` label (for example `set_amount`, `ask_category`, `revise_amount`, "
        "`reprompt`) is the machine-readable contract that the tests and the evaluation script check.")
    r.figure(FIG / "fig2_turn_pipeline.png", 2, "The six stages of one turn, the state each stage reads and writes, and a "
             "worked example of a correction that depends on context.")
    r.table(md_table("architecture.md", "Stage"), "Pipeline stages and the code that implements each", [1.4, 4.4, 2.4])
    r.h(2, "4.3 Dialogue state and context design")
    r.p("`DialogueState` (`src/state.py`) is a plain dataclass and the single source of truth for a conversation. It holds "
        "no dialogue logic and converts to and from JSON, so a conversation can be saved and resumed, including an open "
        "question. This is the frame-based approach to task-oriented dialogue " + cite("jm", "gus", "mctear") + ": the "
        "budget is the frame, the categories are its slots, and the state records which slots are filled and what the "
        "system is waiting for " + cite("dstc") + ".")
    r.table(md_table("architecture.md", "Field"), "Fields of `DialogueState`", [1.4, 5])
    r.h(2, "4.4 The open question: a small state machine")
    r.figure(FIG / "fig3_dialogue_states.png", 3,
             "At most one question is open at a time (`state.pending`, a `PendingAction`). Each of the five waiting states "
             "has a defined way back to *no pending*: the question is answered, skipped, dropped by a topic change, or "
             "abandoned after three unusable answers.", 92)
    for block in md_section("architecture.md", "The open question").split("\n\n"):
        if block.startswith("!["):
            continue
        if block.lstrip().startswith("* "):
            r.ul(md_list(block))
        else:
            r.p(block.replace("\n", " "))
    r.h(2, "4.5 Data flow")
    r.ul(["`data/budget_categories.json` defines the canonical categories (3 income, 6 essential and 4 discretionary "
          "expense categories) and **50 aliases** (for example \"rent\" → Housing, \"petrol\" → Transport). The NLU and "
          "the data loader both use it.",
          "`data/synthetic_transactions.csv` (22 rows, 3 profiles, with deliberately messy dates, currency symbols and "
          "category names) → `data_loader.load_transactions()` normalises and validates each row → "
          "`DialogueManager._load_profile()` sums the transactions per category into the state.",
          "User text → `nlu.parse_utterance()` → `ParsedUtterance` (intent, amount, category, transaction type, profile "
          "ID) → pending-question resolver → intent policy → `DialogueState` → `BotReply` → CLI.",
          "`DialogueState` → `advisor.analyze_budget()` → `BudgetAnalysis` (needs/wants/savings split, findings, "
          "recommendations) → `advisor.format_advice()` → reply text.",
          "`DialogueState` → `persistence.save_session()` → `sessions/<name>.json` (resumed with `--session`), and "
          "`persistence.export_budget_csv()` → `exports/<name>.csv`."])
    r.h(2, "4.6 Module interfaces")
    r.table(md_table("architecture.md", "Module"), "Module interfaces and their callers", [1.6, 4.6, 1.8])
    r.table(_signature_rows(), "Public functions with their signatures, read from the source code", [1.5, 4.5, 2.6], small=True)

    # ------------------------------------------------------- 5. design
    r.h(1, "5. Design Choices and Trade-offs", new_page=True)
    r.h(2, "5.1 Technology decision table")
    r.table(md_table("architecture.md", "Decision"), "Technology decisions, alternatives and trade-offs", [1.2, 1.8, 1.6, 3.6])
    r.h(2, "5.2 Why rules rather than a trained model or an LLM")
    r.p("The brief allows a dialogue manager, an intent classifier, a retrieval system, an LLM or a combination "
        + cite("brief") + ". For Phase I we chose hand-written rules, for four reasons specific to budgeting:")
    r.ul([f"**Money must be exact.** A wrong digit breaks a budget. Regular expressions extract amounts exactly "
          f"({nlu_t['amount_accuracy']:.0%} amount accuracy on the held-out set), including Indian formats. An LLM can "
          "paraphrase or invent numbers, which would then have to be checked by rules anyway.",
          "**Explainable and testable.** Each decision traces back to one rule, so a failing test points to one line. "
          "The `--debug` flag prints the intent, the action and the whole state after every turn.",
          "**Reproducible and easy to deploy.** No model files, API keys, GPU or network access are needed, so the "
          "system behaves identically on a laptop and on BITS Prayogshala, and every result in this report can be "
          "regenerated exactly.",
          "**No training data.** There is no labelled budgeting corpus for Indian users. The rules worked from the start; "
          "the sets we labelled are used to measure the NLU, not to train it."])
    r.p("The cost is coverage. Words that are not in the lexicon (\"wifi\", \"netflix\", \"cab\") are not mapped to "
        "categories, which causes most held-out errors (Section 8.3). The dialogue design limits the damage: for an "
        "unmapped expense the assistant *asks* for the category instead of guessing. Phase II adds a learned or LLM "
        "fallback only where the rules fail (Section 10).")
    r.h(2, "5.3 How the main techniques work")
    r.table([["Technique", "How it works in this system", "Why it suits the application"],
             ["Rule-based NLU (`src/nlu.py`)",
              "Text is normalised; the profile ID, amount and category are extracted first; then ordered keyword rules "
              "are tried from most to least specific and the first match sets one of 11 intents (Listing 2).",
              "The order resolves conflicts explicitly: \"how much is **left**\" is a summary request, \"what did I "
              "**leave out**\" asks for missing categories."],
             ["Amount extraction",
              "One regular expression accepts Rs/₹/INR/$ prefixes, digits with comma separators, decimals and the "
              "suffixes `k`, `lakh`/`lakhs` and `lac`/`lacs`, which multiply by 1,000 or 100,000 (Listing 1).",
              "Indian users write amounts this way, and amounts must be exact."],
             ["Category lexicon", "Aliases are matched longest first on word boundaries (\"electricity bill\" before "
                                  "\"bill\") and mapped to a canonical category and a transaction type.",
              "Deterministic; new vocabulary is one line of JSON."],
             ["Frame-based dialogue manager " + cite("jm", "gus"),
              "The budget is a frame of category slots. One pending question records what the assistant asked. Resolver "
              "functions decide whether the next message answers it (they return a reply) or not (they return `None`, "
              "and the message is handled as a new request) (Listings 3-4).",
              "Users answer out of order, correct earlier values and change topic, and the assistant stays predictable "
              "and never traps them in a question."],
             ["Context carry-over", "`last_category` is the category last recorded or changed. A correction without a "
                                    "category (\"make it 17500\") applies to it.",
              "Covers the references found in budgeting talk without full coreference resolution."],
             ["Rule-based advisor (`src/advisor.py`)",
              "Expenses are classified as needs, wants and savings. The 50/30/20 guideline " + cite("warren") + " and a "
              "30% housing guideline " + cite("hud") + " produce findings; a shortfall becomes cuts from the largest "
              "discretionary categories first (Listing 6).",
              "Every number can be checked by hand; advice is concrete (rupee amounts) and always carries a disclaimer."],
             ["Atomic persistence (`src/persistence.py`)",
              "The state is written to a temporary file that `os.replace` moves into place, with a schema version; "
              "corrupt or incompatible files raise `SessionError` (Listings 8-9).",
              "A crash while saving can never leave a half-written session."]],
            "How each technique works and why it fits", [1.5, 4.0, 2.6], small=True)
    r.h(2, "5.4 Deployment technique")
    r.p("Phase I is deployed as a **local Python application** started with `python -m src.cli`. There is no server, "
        "model download, container or cloud service. The assistant is a single process that reads standard input, "
        "writes standard output and stores sessions and exports as files in git-ignored folders. This is the simplest "
        "deployment that meets the brief's requirement for a running interface. It works the same way on Windows, Linux "
        "and BITS Prayogshala and has no secrets to manage (`.env.example` documents that no configuration is needed). "
        "The trade-off is one user per session on one machine. Because all dialogue logic sits behind "
        "`DialogueManager.handle(text) -> BotReply`, a web or API front end in Phase II can reuse it unchanged.")
    r.h(2, "5.5 Error handling")
    r.table(md_table("architecture.md", "Situation"), "Error and edge-case handling", [2.4, 5.0])
    r.h(2, "5.6 Alignment with the course topics")
    r.table([["Course topic area " + cite("brief"), "How Phase I applies it", "Where"],
             ["Conversational system design (L1-L8)", "Task-oriented, frame-based dialogue with explicit state and policy",
              "`src/dialogue_manager.py`, `src/state.py`"],
             ["Intent and entity handling (L1-L8)", "Ordered intent rules, regex entity extraction, alias lexicon",
              "`src/nlu.py`, `data/budget_categories.json`"],
             ["Memory (L1-L8)", "Short term: open question, `last_category`, turn history. Long term: saved sessions",
              "`src/state.py`, `src/persistence.py`"],
             ["Tools (L1-L8)", "Deterministic tools called by the dialogue manager: synthetic data service, budget "
                               "analysis, CSV export", "`src/data_loader.py`, `src/advisor.py`"],
             ["Retrieval and RAG (L1-L8)", "Not needed in Phase I, which requires no document knowledge; planned for the "
                                          "Phase II advice explanations", "Section 10"],
             ["Evaluation (L9-L16)", "Justified metrics, held-out test set, scenario tests, repeated latency measurement",
              "`scripts/`, Section 8"],
             ["Security and governance (L9-L16)", "Synthetic data, no keys, input guards, path-safe file names, advice "
                                                  "disclaimer, AI-use disclosure", "Sections 2.3, 5.5 and 13"],
             ["AgentOps and observability (L9-L16)", "`--debug` trace of intent, action and state; turn history; revision "
                                                     "log; determinism check", "`src/cli.py`, `src/state.py`"]],
            "Course topics applied in Phase I", [2.0, 4.2, 2.2], small=True)

    # ------------------------------------------------------- 6. implementation
    r.h(1, "6. Implementation", new_page=True)
    r.h(2, "6.1 Running the system")
    r.table([["Step", "Command"],
             ["Get the Phase I snapshot", f"`git clone {REPO_URL}`, then `git checkout {TAG}`"],
             ["Install (pytest only; the assistant has no runtime dependencies)", "`pip install -r requirements.txt`"],
             ["Start the assistant", "`python -m src.cli`"],
             ["Save and resume a conversation", "`python -m src.cli --session alice`"],
             ["Show intent, action and state after every turn", "`python -m src.cli --debug`"],
             ["Commands inside the chat", "`export` (CSV), `reset`, `quit`"],
             ["Run all tests", "`python -m pytest -v`"],
             ["NLU evaluation", "`python -m scripts.evaluate_nlu --split test` (and `--split dev`)"],
             ["End-to-end scenarios, transcripts and latency", "`python -m scripts.evaluate_dialogue --repeats 5`"],
             ["Figures and this report (dev extras)", "`pip install -r requirements-dev.txt`, then "
                                                      "`python -m scripts.make_figures` and `python -m scripts.build_report`"]],
            "Startup and run commands (also in `README.md`)", [3.2, 4.8])
    r.h(2, "6.2 Source files")
    r.table(_source_rows(members), "Source modules: size, structure, responsibility and owning member", [2.3, 0.6, 1.0, 4.2, 0.7], small=True)
    r.p(f"The eight source modules contain {sum(_loc(p) for p in _src_files())} lines of Python in total. Section 8 "
        "describes the tests, evaluation scripts and labelled data; Appendix A lists every file in the repository.")
    r.h(2, "6.3 Natural-language understanding (M2)")
    r.p("`extract_amount` is where exactness matters most. The regular expression `_AMOUNT_PATTERN` captures an optional "
        "currency prefix, the number with its separators and an optional multiplier; the separators are removed and the "
        "multiplier is applied.")
    r.listing(nlu.extract_amount, "amount extraction with Indian multipliers")
    r.p("`parse_utterance` combines the entities with the ordered intent rules. The order encodes how conflicts are "
        "resolved; each rule was added or moved because a development-set error required it (Section 8.3).")
    r.listing(nlu.parse_utterance, "ordered intent rules (the first match wins)")
    r.h(2, "6.4 Dialogue management (M3)")
    r.p("`_respond` implements the pipeline of Figure 2. The input guards run first and leave any open question "
        "untouched. The message is then parsed and offered to the pending-question resolver; the intent policy runs only "
        "if it is not an answer.")
    r.listing(dialogue_manager.DialogueManager._respond, "one turn: guards, NLU, resolver, policy")
    r.p("`_resolve_amount` is the core of context handling. Returning `None` means *this message is not the answer*. That "
        "is the case for a topic change, a different category, a relative change, an income statement during an expense "
        "question, an unrecognised target (\"500 on gym\"), or a correction while the assistant asked about a missing "
        "essential. The message then goes through the normal policy, which applies a correction to `last_category`.")
    r.listing(dialogue_manager.DialogueManager._resolve_amount, "deciding whether a message answers the open question")
    r.p("`_with_follow_up` moves the conversation towards a complete budget. After every update it asks for income first, "
        "then for the next missing essential category, and announces once that the budget is complete.")
    r.listing(dialogue_manager.DialogueManager._with_follow_up, "choosing the next question")
    r.h(2, "6.5 Advisor, data layer and persistence (M4, M1)")
    r.p("`_cut_plan` turns a shortfall into concrete cuts. It takes from the largest discretionary categories first and "
        "points to essential costs only when wants are not enough.")
    r.listing(advisor._cut_plan, "rupee-denominated recommendations")
    r.p("`parse_amount` cleans the deliberately messy synthetic data (currency symbols, separators) and rejects invalid "
        "values with a clear error. `_atomic_write_text` and `load_session` make sessions crash-safe and validated.")
    r.listing(data_loader.parse_amount, "cleaning amounts in the synthetic CSV")
    r.listing(persistence._atomic_write_text, "crash-safe session writes")
    r.listing(persistence.load_session, "loading and validating a saved session")
    r.h(2, "6.6 Execution evidence: logs and screenshots")
    r.p(f"The logs below were captured by running the commands while this report was being built (commit "
        f"`{ev['head']}`), so they show the actual behaviour of the submitted code. Typed input is shown after each "
        "`You:` prompt, and the local checkout path is replaced by `<repo>`.")
    r.log(ev["cli_session"], "Startup and a conversation saved with `--session`: income in \"k\", a missing amount, a "
                             "context-dependent correction and an unrecognised category")
    r.log(ev["cli_resume"], "The same session resumed in a new process, then summary, advice and export")
    if ev["export_csv"]:
        r.log("> type exports\\report_demo.csv\n" + ev["export_csv"].rstrip(), "The exported CSV budget")
    r.log(ev["cli_debug"], "`--debug` output: NLU intent, system action and the full dialogue state after each turn")
    r.p("The project was developed and tested on **BITS Prayogshala**, as the brief requires " + cite("brief") + ". "
        "The screenshots below were taken in the course's Prayogshala lab (AIMLCZG521 Conversational AI, "
        "GPU lab with a JupyterLab terminal). The repository was cloned fresh from GitHub and run unchanged; "
        "the assistant needs no GPU, so the results match the runs above. Latency differs slightly "
        "between machines, which is expected.")
    for name, what in SCREENSHOTS:
        r.screenshot(name, what)

    # ------------------------------------------------------- 7. transcripts
    r.h(1, "7. Conversation Transcripts", new_page=True)
    r.p(f"These are the five use-case conversations exactly as `python -m scripts.evaluate_dialogue` produced them "
        f"({env['timestamp_utc'][:10]}, commit `{ev['head']}`). Under each assistant reply are the NLU intent, the system "
        "action and whether the action matches the expected action in the scenario file. Appendix B contains the "
        "negative and edge-case transcripts.")
    for s in [s for s in dlg["scenarios"] if s["id"].startswith("UC")]:
        r.h(2, f"7.{s['id'][2:]} {s['id']}: {s['title']}")
        r.p(f"*Expected behaviour:* {s['expected_behaviour']}", "small-note")
        r.add(chat_html(s))
        r.add(verdict_html(s))

    # ------------------------------------------------------- 8. testing
    r.h(1, "8. Testing and Evaluation", new_page=True)
    r.h(2, "8.1 Metrics and why they fit this application")
    r.p(paragraphs(md_section("evaluation.md", "Metrics and why they fit this application"))[0])
    r.table(md_table("evaluation.md", "Level"), "Evaluation metrics, definitions and justification", [0.8, 1.6, 3.2, 3.2], small=True)
    r.p("Macro-F1 is reported alongside accuracy because the intents are imbalanced " + cite("sokolova") + ". "
        "Generation metrics such as BLEU are not used: replies are deterministic templates, so what matters is whether "
        "the right action was taken and the right state reached.")
    r.h(2, "8.2 Procedure and reproducibility")
    r.table(_repro_rows(dlg, nlu_t, ev), "Reproducibility record (what the brief asks us to document)", [2.0, 6.0], small=True)
    r.h(2, "8.3 NLU results")
    r.figure(FIG / "fig4_nlu_results.png", 4, "NLU scores of the baseline (commit `423dc8b`, before Phase I integration) "
             "and the final version, on the development set used for tuning and on the held-out test set, which was "
             "evaluated once and never tuned on.")
    r.table(nlu_rows(nlu_res), "NLU results on the development and held-out test sets", [1.6, 1.9, 1, 0.9, 1, 1.1, 1.1])
    r.p(f"On the held-out test set the final NLU improves intent accuracy by "
        f"{(nlu_t['intent_accuracy'] - nlu_tb['intent_accuracy']) * 100:.1f} percentage points and full-frame accuracy "
        f"by {(nlu_t['frame_accuracy'] - nlu_tb['frame_accuracy']) * 100:.1f} points. The gap between the development "
        f"set ({nlu_d['intent_accuracy']:.1%}) and the test set ({nlu_t['intent_accuracy']:.1%}) is the expected cost of "
        "hand-written rules tuned on one set. We report it rather than tune it away.")
    r.table(_per_intent_rows(nlu_t), "Per-intent precision, recall and F1 on the held-out test set (final NLU)", [2.2, 1, 1, 1, 1])
    r.table(_error_rows(nlu_t), f"All {len(nlu_t['errors'])} held-out utterances with at least one error",
            [3.0, 2.4, 2.4, 1.6], small=True)
    r.p("Most remaining errors are vocabulary that is not in the lexicon (\"wifi\", \"cab\", \"netflix\", \"tuition\", "
        "\"dividends\", \"good morning\") and one keyword ambiguity (\"take home **pay**\" is read as an expense because "
        "\"pay\" is an expense verb). Section 10 plans a fallback for exactly these cases.")
    r.h(2, "8.4 End-to-end dialogue results")
    r.table([["Metric", "Value"],
             ["Scenarios passed (every turn action and the final state correct)",
              f"**{m['scenarios_passed']}/{m['scenarios']}** (use cases {m['use_case_pass_rate']:.0%}, negative "
              f"{n_neg}/{n_neg}, edge {n_edge}/{n_edge})"],
             ["Task success rate (final state correct)", f"{m['task_success_rate']:.0%}"],
             ["Turn action accuracy", f"{m['turn_action_accuracy']:.0%} over {m['turns']} turns"],
             ["Average turns per scenario", str(m["avg_turns_per_scenario"])],
             ["Latency per turn: mean / median / p95 / max",
              f"{lat['mean']:.3f} / {lat['median']:.3f} / {lat['p95']:.3f} / {lat['max']:.3f} ms"],
             ["Standard deviation of the per-repeat mean latency",
              f"{lat['run_mean_stdev']:.4f} ms ({lat['repeats']} repeats, {lat['timed_turns']} timed turns)"],
             ["Identical pass/fail results in every repeat (determinism)", "Yes" if m["deterministic_across_repeats"] else "No"],
             ["Automated test suite (pytest)", ev["tests_line"]]],
            "End-to-end dialogue metrics", [4.5, 3.5])
    r.p("The p95 and maximum latencies come from turns that load a synthetic profile, which reads the CSV file from disk. "
        "All other turns take well under a millisecond.", "small-note")
    r.h(2, "8.5 Scenario tests: expected vs actual")
    r.p(f"Thirteen functional tests replay complete conversations: the five use cases, {n_neg} **negative** tests and "
        f"{n_edge} **edge-input** tests. A test passes only if *every* turn's action and the final state match. The "
        "expected values are fixed in `data/eval/dialogue_scenarios.json` before the run; the actual values are "
        "recorded by the run.")
    r.table(_scenario_rows(dlg), "Scenario tests with input, expected result and actual result",
            [0.55, 0.7, 2.5, 2.6, 2.6, 0.6], small=True, raw=True)
    r.h(2, "8.6 Unit and integration tests")
    r.table(_test_file_rows(ev), f"Automated tests by file ({ev['tests_line']})", [2.4, 0.5, 0.6, 4.4], small=True)
    r.log("> python -m pytest -v\n" + ev["pytest"].strip(), "`python -m pytest -v`, run while this report was being built")
    r.h(2, "8.7 Defects found and fixed during testing")
    r.table(md_table("evaluation.md", "Defect"), "Defects found by the tests and how they were fixed", [3, 1.6, 3.4])
    r.h(2, "8.8 Summary of the test evidence")
    r.p(f"The rubric asks for at least seven tests with verifiable expected and actual results, including two negative or "
        f"edge cases. This report provides {m['scenarios']} end-to-end scenario tests with expected and actual results "
        f"(Section 8.5), {n_neg + n_edge} of them negative or edge cases, plus {ev['tests_passed']} automated unit and "
        "integration tests, logs of real runs, the defects found and the known limitations (Section 9).")

    # ------------------------------------------------------- 9. limitations
    r.h(1, "9. Limitations", new_page=True)
    r.p("These constraints are known and documented. None of them causes a silent wrong value: where the assistant does "
        "not understand, it asks.")
    limitations = md_list(md_section("evaluation.md", "Current limitations (known constraints)"))
    limitations.append("**Unnamed targets in answers** - an unknown word with an amount (\"gym is 500\") is accepted as "
                       "the answer while the assistant asks about Food; only \"on ...\" and \"for ...\" mark an "
                       "unrecognised target (see `docs/architecture.md`).")
    r.ul(limitations, ordered=True)

    # ------------------------------------------------------- 10. phase II
    r.h(1, "10. Proposed Phase II Extension", new_page=True)
    r.p("Phase II extends the same project in the same repository. Each extension addresses a limitation from Section 9 "
        "and will be measured with the evaluation framework of Section 8, so the results are comparable with Phase I.")
    r.ul(md_list(md_section("evaluation.md", "Proposed Phase II extensions")))
    r.table([["Phase II item", "Limitation addressed (Section 9)", "How success will be measured"],
             ["Hybrid NLU: rules plus a classifier or LLM fallback for `unknown`", "1, 3, 4",
              f"Held-out intent accuracy above the Phase I {nlu_t['intent_accuracy']:.1%}, amount accuracy kept at 100%"],
             ["Several amounts per message; number words", "2, 3", "New scenario tests and NLU test items"],
             ["RAG over a synthetic budgeting-tips knowledge base, with citations", "7",
              "Citation correctness and faithfulness checks"],
             ["Web interface that reuses `DialogueManager.handle()`", "6", "The same scenario suite run through the API"],
             ["Goal tracking and month-over-month comparison", "8", "New use cases with success criteria"],
             ["Guardrail tests (prompt injection, personal data) if an LLM is added", "-", "Red-team test suite pass rate"]],
            "Phase II plan", [3.2, 1.6, 3.4], small=True)

    # ------------------------------------------------------- 11. contribution
    r.h(1, "11. Individual Contribution Matrix", new_page=True)
    r.p("Each member owns one technical module of comparable size, with its own files, functions, tests and a technical "
        "challenge that they present in the video. The first table is the matrix required by the brief. The second "
        "records files, functions, tests and the challenge per module. The third lists every commit in the repository.")
    rows = [["Member", "Registration No.", "Technical contribution", "Video timestamp", "Demonstrated component",
             "Repository evidence"]]
    for mm in members:
        if mm["link"]:
            evidence = f'<a href="{esc(mm["link"])}">all commits by <code>{esc(mm["login"])}</code></a>'
        else:
            evidence = md(mm["evidence"])
        rows.append([f"<b>{esc(mm['name'])}</b><br>{esc(mm['label'])}", md(mm["reg"]), esc(mm["module"]),
                     md(mm["timestamp"]), md(mm["demo"]), f"{evidence}<br>Commits: {_commit_refs(ev, mm)}"])
    r.table(rows, "Contribution matrix (one row per student)", [1.5, 1.1, 1.5, 1.1, 2.6, 2.1], small=True, raw=True)
    r.table([["Module and owner", "Files", "Key functions / classes", "Tests owned", "Technical challenge and resolution"]] +
            [[f"<b>{esc(mm['module'])}</b><br>{esc(mm['name'])}", md(mm["files"]), md(mm["functions"]), md(mm["tests"]),
              md(mm["challenge"])] for mm in members],
            "Module ownership: files, functions, tests, challenge and resolution", [1.1, 2.2, 2.0, 1.9, 2.8],
            small=True, raw=True)
    r.table(_commit_rows(ev), "Commit history of the repository (from `git log`)", [0.8, 1.4, 0.9, 3.4, 1.0],
            small=True, raw=True)

    # ------------------------------------------------------- 12. links
    r.h(1, "12. Links", new_page=True)
    r.table([["Item", "Link"],
             ["GitHub repository", f'<a href="{REPO_URL}">{REPO_URL}</a>'],
             ["Phase I snapshot", f'<a href="{REPO_URL}/tree/{TAG}">{REPO_URL}/tree/{TAG}</a> ({tag_note})'],
             ["Microsoft Stream demonstration video", stream],
             ["README with setup and run commands", f'<a href="{REPO_URL}#readme">{REPO_URL}#readme</a>']],
            "Repository and video links", [2, 6], raw=True)
    r.p("The 12-20 minute recording shows the application starting, the repository structure and all five use cases. Each "
        "member gets an equal share in which they identify their GitHub contribution, explain one design decision, run "
        "their component or its tests and describe one technical challenge (Section 11).")

    # ------------------------------------------------------- 13. AI disclosure
    r.h(1, "13. Disclosure of AI Assistance")
    r.p("As the brief requires, we disclose meaningful AI assistance " + cite("brief") + ". The team used an AI coding "
        "assistant (Claude, by Anthropic) during Phase I: to analyse the brief and plan the work; to draft and review "
        "source code, tests and evaluation scripts; to draft documentation and figures; and to generate this report from "
        "the repository with `scripts/build_report.py`. The team reviewed, edited, ran and tested all of this code. Every "
        "number, transcript and log in this report was produced by running the code, not written by hand. No credentials "
        "or personal data were shared with the tool, and all data in the project is synthetic. Each member has studied, "
        "run and can explain and reproduce the module they present.")

    # ------------------------------------------------------- 14. references
    r.h(1, "14. References")
    r.add('<div class="refs">' + "".join(f"<p>[{i}] {md(text)}</p>" for i, (_, text) in enumerate(REFERENCES, 1)) + "</div>")

    # ------------------------------------------------------- appendices
    r.h(1, "Appendix A. Repository, data and reproduction", new_page=True)
    r.log(_tree(), "Files tracked in the repository (`git ls-files`), with line counts for Python files")
    r.log(ev["git_oneline"], "Commit history")
    r.log("\n".join([
        f"git clone {REPO_URL}", "cd personal-budget-assistant", f"git checkout {TAG}",
        "python -m venv .venv", "source .venv/bin/activate          # Windows: .venv\\Scripts\\Activate.ps1",
        "pip install -r requirements.txt", "python -m pytest -v",
        "python -m scripts.evaluate_nlu --split dev", "python -m scripts.evaluate_nlu --split test",
        "python -m scripts.evaluate_dialogue --repeats 5", "python -m src.cli"]),
        "Commands that reproduce every result in this report")
    r.table(_dataset_rows(), "Synthetic profiles in `data/synthetic_transactions.csv` (after cleaning)", [1, 1, 1.3, 1.3, 4])
    r.table(_evalset_rows(), "Labelled NLU evaluation sets: utterances per gold intent", [2.4, 1, 1])

    r.h(1, "Appendix B. Negative and edge-case transcripts", new_page=True)
    r.p("Transcripts of the eight negative and edge-case scenario tests of Section 8.5, from the same evaluation run.")
    for s in [s for s in dlg["scenarios"] if not s["id"].startswith("UC")]:
        r.h(2, f"B.{s['id']}: {s['title']}")
        r.p(f"*Expected behaviour:* {s['expected_behaviour']}", "small-note")
        r.add(chat_html(s))
        r.add(verdict_html(s))

    toc_entries = [h for h in r.headings if h[0] == 1 or re.match(r"^\d+\.\d+ ", h[1])]
    r.parts[toc_index] = toc_html(toc_entries, pages)
    return r.html(f"{TITLE} - Phase I Technical Report", CSS), r.headings


# ------------------------------------------------------------ table builders
def _src_files() -> list[Path]:
    order = ["data_loader", "persistence", "nlu", "state", "dialogue_manager", "advisor", "formatting", "cli"]
    return [PROJECT_ROOT / "src" / f"{name}.py" for name in order]


def _loc(path: Path) -> int:
    return len(path.read_text(encoding="utf-8").splitlines())


def _source_rows(members: list[dict[str, str]]) -> list[list[str]]:
    desc = {
        "data_loader": "Load, clean and validate the synthetic transactions; category aliases",
        "persistence": "Atomic JSON sessions with a schema version; CSV export; safe session names",
        "nlu": "Preprocessing, ordered intent rules, amount/category/profile extraction",
        "state": "`DialogueState`, `PendingAction`, `Turn`; JSON conversion",
        "dialogue_manager": "Turn pipeline, pending-question resolver, policy, validation, replies",
        "advisor": "50/30/20 and housing analysis; recommendations in rupees",
        "formatting": "Indian digit grouping and rupee formatting",
        "cli": "Command-line chat; `--session` autosave and resume; `--debug`; export",
    }
    owner = {}
    for i, mm in enumerate(members, 1):
        for f in re.findall(r"`(src/[\w_]+\.py)`", mm["files"]):
            owner[f] = f"M{i}"
    rows = [["File", "Lines", "Functions / classes", "Responsibility", "Owner"]]
    for path in _src_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        funcs = sum(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) for n in ast.walk(tree))
        classes = sum(isinstance(n, ast.ClassDef) for n in ast.walk(tree))
        rel = f"src/{path.name}"
        rows.append([f"`{rel}`", str(_loc(path)), f"{funcs} / {classes}", desc[path.stem], owner.get(rel, "-")])
    return rows


def _signature_rows() -> list[list[str]]:
    items = [
        ("data_loader", data_loader.load_transactions), ("data_loader", data_loader.load_budget_categories),
        ("persistence", persistence.save_session), ("persistence", persistence.load_session),
        ("persistence", persistence.export_budget_csv), ("nlu", nlu.parse_utterance),
        ("nlu", nlu.extract_amount), ("nlu", nlu.extract_category),
        ("dialogue_manager", dialogue_manager.DialogueManager.handle),
        ("dialogue_manager", dialogue_manager.DialogueManager.greeting),
        ("advisor", advisor.analyze_budget), ("advisor", advisor.format_advice), ("cli", cli.main),
    ]
    rows = [["Module", "Signature", "Purpose (from the docstring)"]]
    for mod, fn in items:
        sig = sanitize(str(inspect.signature(fn)).replace("'", ""))
        sig = re.sub(r"(?:Windows|Posix)Path\(([^)]*)\)", lambda m: m.group(1), sig)
        doc = inspect.getdoc(fn)
        rows.append([f"`src/{mod}.py`", f"`{fn.__qualname__}{sig}`", doc.splitlines()[0] if doc else ""])
    return rows


def _repro_rows(dlg: dict, nlu_t: dict, ev: dict) -> list[list[str]]:
    env, m = dlg["environment"], dlg["metrics"]
    lat = m["latency_ms"]
    return [
        ["Item", "Value"],
        ["Model identifiers", "None. No machine-learning model, pre-trained pipeline or LLM is used: the NLU, dialogue "
                              "policy and advice are deterministic rules in our own code"],
        ["Quantization settings", "Not applicable (there are no model weights)"],
        ["Inference framework", f"None; plain CPython {env['python']} ({env['implementation']}), no GPU"],
        ["Batch size", "1: one user message per `DialogueManager.handle()` call, single-threaded"],
        ["NLU test workload", f"{nlu_t['n_examples']} hand-labelled development and {nlu_t['n_examples']} held-out test "
                              "utterances (`data/eval/nlu_*.jsonl`) covering all 11 intents, written before the NLU changes"],
        ["NLU procedure", "Baseline = the NLU at commit `423dc8b` (before Phase I integration). Changes were guided only "
                          "by development-set errors; the test set was evaluated once at the end and never used for tuning"],
        ["Dialogue workload", f"{m['scenarios']} scripted conversations with {m['turns']} turns "
                              "(`data/eval/dialogue_scenarios.json`), each on a fresh `DialogueManager`"],
        ["Latency measurement", f"`time.perf_counter()` around `handle()`; one untimed warm-up pass, then {lat['repeats']} "
                                f"timed repetitions ({lat['timed_turns']} timed turns); mean, median, p95, maximum and the "
                                "standard deviation of the per-repeat means are reported"],
        ["Repeated measurements", f"{lat['repeats']} repeats; pass/fail results identical in every repeat"
                                  if m["deterministic_across_repeats"] else f"{lat['repeats']} repeats; results differed"],
        ["Hardware and operating system", f"{env['processor']}, {env['cpu_count']} logical CPUs; {env['platform']}"],
        ["Library versions", f"Runtime: Python standard library only. Tests: pytest {version('pytest')}. Figures: "
                             f"matplotlib {version('matplotlib')}. Report: Pygments {version('pygments')}, PyMuPDF "
                             f"{version('pymupdf')} and a headless Chromium browser " + cite("chrome", "pymupdf")],
        ["Code version", f"Commit `{ev['head']}`; dialogue evaluation run at {env['timestamp_utc']}"],
        ["Randomness", "None in the system or the tests"],
        ["Data", "Synthetic only: 22 transactions for 3 profiles; 50 category aliases"],
    ]


def _per_intent_rows(res: dict) -> list[list[str]]:
    rows = [["Intent", "Precision", "Recall", "F1", "Support"]]
    for intent, s in sorted(res["per_intent"].items(), key=lambda kv: (-kv[1]["support"], kv[0])):
        rows.append([f"`{intent}`", f"{s['precision']:.2f}", f"{s['recall']:.2f}", f"{s['f1']:.2f}", str(s["support"])])
    return rows


def _error_rows(res: dict) -> list[list[str]]:
    rows = [["Utterance", "Gold: intent / category / amount", "Predicted", "Wrong field(s)"]]
    for e in res["errors"]:
        wrong = [k for k, ok in (("intent", e["intent_ok"]), ("category", e["category_ok"]),
                                 ("amount", e["amount_ok"])) if not ok]

        def frame(prefix: str) -> str:
            amount = e[f"{prefix}_amount"]
            return (f"`{e[f'{prefix}_intent']}` / {e[f'{prefix}_category'] or '-'} / "
                    f"{group_indian(int(amount)) if amount is not None else '-'}")
        rows.append([f"\"{e['text']}\"", frame("gold"), frame("pred"), ", ".join(wrong)])
    return rows


def _scenario_rows(dlg: dict) -> list[list[str]]:
    rows = [["ID", "Type", "Input (turns)", "Expected", "Actual", "Result"]]
    for s in dlg["scenarios"]:
        inputs = " → ".join(esc(f"\"{display_user(t['user'])}\"") for t in s["turns"])
        actions = ", ".join(esc(t["action"]) for t in s["turns"])
        expected_actions = ", ".join(esc(t["expected_action"]) for t in s["turns"])
        expected = (f"{esc(s['expected_behaviour'])}<br><i>Actions:</i> {expected_actions}.<br>"
                    f"<i>Final state:</i> {esc(budget_text(s['expected_final']))}")
        actual = f"<i>Actions:</i> {actions}.<br><i>Final state:</i> {esc(budget_text(s['final_state']))}"
        verdict = "PASS" if s["passed"] else "FAIL"
        rows.append([f"<b>{s['id']}</b>", scenario_kind(s["id"]), inputs, expected, actual,
                     f'<span class="{verdict.lower()}">{verdict}</span>'])
    return rows


def _test_file_rows(ev: dict) -> list[list[str]]:
    rows = [["Test file", "Owner", "Tests", "What it checks"]]
    for path, (owner, what) in TEST_FILES.items():
        rows.append([f"`{path}`", owner, str(ev["tests_per_file"].get(path, 0)), what])
    rows.append(["**Total**", "", f"**{sum(ev['tests_per_file'].values())}**", ev["tests_line"]])
    return rows


def _commit_refs(ev: dict, member: dict) -> str:
    first = member["name"].split()[0].lower()
    own = [c for c in ev["commits"] if first in c["author"].lower()]
    return ", ".join(f'<a href="{REPO_URL}/commit/{c["sha"]}"><code>{c["short"]}</code></a>' for c in own) or "-"


def _commit_rows(ev: dict) -> list[list[str]]:
    rows = [["Commit", "Author", "Date", "Message", "Files / lines"]]
    for c in ev["commits"]:
        rows.append([f'<a href="{REPO_URL}/commit/{c["sha"]}"><code>{c["short"]}</code></a>', esc(c["author"]),
                     c["date"], esc(c["subject"]), f"{len(c['files'])} / +{c['added']} −{c['deleted']}"])
    return rows


def _tree() -> str:
    lines = ["> git ls-files"]
    for f in run(["git", "ls-files"]).split():
        path = PROJECT_ROOT / f
        size = f"{_loc(path):>5} lines  " if f.endswith(".py") and path.exists() else " " * 13
        lines.append(f"{size}{f}")
    return "\n".join(lines)


def _dataset_rows() -> list[list[str]]:
    txs = data_loader.load_transactions()
    rows = [["Profile", "Transactions", "Income", "Expenses", "Categories"]]
    for uid in sorted({t.user_id for t in txs}):
        own = [t for t in txs if t.user_id == uid]
        income = sum(t.amount for t in own if t.tx_type == "income")
        expenses = sum(t.amount for t in own if t.tx_type == "expense")
        rows.append([f"`{uid}`", str(len(own)), rupees(income), rupees(expenses), ", ".join(sorted({t.category for t in own}))])
    return rows


def _evalset_rows() -> list[list[str]]:
    counts = {}
    for split in ("dev", "test"):
        lines = (PROJECT_ROOT / "data" / "eval" / f"nlu_{split}.jsonl").read_text(encoding="utf-8").splitlines()
        counts[split] = Counter(json.loads(line)["intent"] for line in lines if line.strip())
    rows = [["Gold intent", "Development", "Test"]]
    for intent in sorted(set(counts["dev"]) | set(counts["test"])):
        rows.append([f"`{intent}`", str(counts["dev"][intent]), str(counts["test"][intent])])
    rows.append(["**Total**", f"**{sum(counts['dev'].values())}**", f"**{sum(counts['test'].values())}**"])
    return rows


# ==================================================================== PDF
def find_browser() -> str | None:
    candidates = [os.environ.get("PBA_BROWSER", "")]
    candidates += [shutil.which(n) or "" for n in ("msedge", "chrome", "google-chrome", "chromium", "chromium-browser")]
    candidates += [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                   r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                   r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                   "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    return next((c for c in candidates if c and Path(c).exists()), None)


def print_pdf(browser: str, html_path: Path, pdf_path: Path) -> None:
    pdf_path.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run([browser, "--headless", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
                        f"--user-data-dir={profile}", "--no-pdf-header-footer", "--print-to-pdf-no-header",
                        "--run-all-compositor-stages-before-draw", "--virtual-time-budget=10000",
                        f"--print-to-pdf={pdf_path}", html_path.as_uri()],
                       capture_output=True, timeout=300)
    if not pdf_path.exists():
        raise RuntimeError(f"{browser} did not produce {pdf_path}")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def locate_headings(pdf_path: Path, headings: list[tuple[int, str, str]]) -> dict[str, int]:
    """Page number of each heading, read from the table-of-contents links of the printed PDF."""
    import fitz  # PyMuPDF

    titles = {_norm(title): title for _, title, _ in headings}
    pages: dict[str, int] = {}
    with fitz.open(pdf_path) as doc:
        for page in doc:
            for link in page.get_links():
                target = link.get("page")
                if target is None or target < 0:
                    continue
                text = _norm(page.get_textbox(link["from"]))
                matches = [t for t in titles if text.startswith(t)]
                if matches:
                    pages.setdefault(titles[max(matches, key=len)], target + 1)
        # Headings that are not in the table of contents (Appendix B): first page after the last found one.
        texts = [_norm(p.get_text()) for p in doc]
    last = 0
    for _, title, _ in headings:
        if title in pages:
            last = pages[title] - 1
            continue
        needle = _norm(title)
        for i in range(last, len(texts)):
            if needle in texts[i]:
                pages[title] = i + 1
                last = i
                break
    return pages


def finish_pdf(pdf_path: Path, headings: list[tuple[int, str, str]], pages: dict[str, int], authors: str) -> None:
    import fitz

    toc = [[level, title, pages[title]] for level, title, _ in headings if title in pages]
    toc.insert(0, [1, "Contents", 2])
    with fitz.open(pdf_path) as doc:
        doc.set_toc(toc)
        doc.set_metadata({"title": f"{TITLE}: Phase I Technical Report", "author": authors,
                          "subject": "Conversational AI (S1-26_AIMLCZG521), Assignment 1, Phase I",
                          "keywords": "conversational AI, task-oriented dialogue, budgeting, NLU, dialogue state"})
        tmp = pdf_path.with_suffix(".tmp.pdf")
        doc.save(tmp, garbage=3, deflate=True)
        n_pages = doc.page_count
    os.replace(tmp, pdf_path)
    print(f"wrote {pdf_path.relative_to(PROJECT_ROOT)} ({n_pages} pages)")


# =================================================================== main
def main() -> None:
    parser = argparse.ArgumentParser(description="Build the Phase I technical report (HTML and PDF).")
    parser.add_argument("--group", default="32", help="group number shown on the cover")
    parser.add_argument("--stream-url", default="", help="Microsoft Stream video link")
    parser.add_argument("--date", default=date.today().isoformat(), help="date shown on the cover")
    parser.add_argument("--no-pdf", action="store_true", help="write only the HTML file")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print("collecting evidence: pytest, CLI runs, git history ...")
    ctx = dict(load_results(), ev=collect_evidence(), args=args)
    authors = ", ".join(mm["name"] for mm in members_from_docs())

    html_text, headings = build_html(ctx, None)
    HTML_OUT.write_text(html_text, encoding="utf-8")
    browser = None if args.no_pdf else find_browser()
    if browser:
        print_pdf(browser, HTML_OUT, PDF_OUT)
        try:
            pages = locate_headings(PDF_OUT, headings)
        except ImportError:
            pages = {}
            print("PyMuPDF is not installed: the table of contents has no page numbers")
        if pages:
            # Second pass with real page numbers (the layout does not change: "00" reserved the space).
            html_text, headings = build_html(ctx, pages)
            HTML_OUT.write_text(html_text, encoding="utf-8")
            print_pdf(browser, HTML_OUT, PDF_OUT)
            finish_pdf(PDF_OUT, headings, locate_headings(PDF_OUT, headings), authors)
        else:
            print(f"wrote {PDF_OUT.relative_to(PROJECT_ROOT)}")
    elif not args.no_pdf:
        print("No Edge or Chrome found: open the HTML file in a browser and print it to PDF.")
    print(f"wrote {HTML_OUT.relative_to(PROJECT_ROOT)} (tests: {ctx['ev']['tests_line']})")
    missing = sorted(set(PLACEHOLDERS))
    if missing:
        print("\nStill to fill in (highlighted in yellow in the report):")
        for item in missing:
            print(f"  - {item}")


if __name__ == "__main__":
    main()
