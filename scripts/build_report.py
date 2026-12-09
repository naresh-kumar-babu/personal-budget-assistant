"""Build the Phase I technical report (DOCX) from the repository's docs and results.

Usage::

    pip install -r requirements-dev.txt
    python -m scripts.evaluate_nlu --split dev  --label final
    python -m scripts.evaluate_nlu --split test --label final
    python -m scripts.evaluate_dialogue
    python -m scripts.make_figures
    python -m scripts.build_report        # -> docs/report/Technical_Report_Phase1.docx

Tables are read from docs/*.md and numbers from results/*.json and a live pytest run, so the
report always matches the code. Text highlighted in yellow is a placeholder the team must fill
in (names, registration numbers, links, screenshots). Open the file in Word or Google Docs,
update the table of contents, add screenshots, then export to PDF.
"""

from __future__ import annotations

import inspect
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from src import advisor, dialogue_manager
from src.data_loader import PROJECT_ROOT

DOCS = PROJECT_ROOT / "docs"
FIG = DOCS / "figures"
RESULTS = PROJECT_ROOT / "results"
OUT = DOCS / "report" / "Technical_Report_Phase1.docx"
REPO_URL = "https://github.com/naresh-kumar-babu/personal-budget-assistant"

ACCENT = RGBColor(0x1B, 0x4F, 0x8C)
_INLINE = re.compile(r"(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|`[^`]+`|\[[^\]]*\])")


# ---------------------------------------------------------------- helpers
def load_json(name: str) -> dict:
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def md_table(md_file: str, first_header: str) -> list[list[str]]:
    """Return the rows (header first) of the Markdown table whose first header cell matches."""
    lines = (DOCS / md_file).read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if line.startswith("|"):
            cells = _split_row(line)
            if cells and cells[0] == first_header:
                rows = [cells]
                for nxt in lines[i + 2:]:
                    if not nxt.startswith("|"):
                        break
                    rows.append(_split_row(nxt))
                return rows
    raise ValueError(f"table starting with {first_header!r} not found in {md_file}")


def _split_row(line: str) -> list[str]:
    parts = re.split(r"(?<!\\)\|", line.strip())[1:-1]
    return [p.strip().replace("\\|", "|") for p in parts]


def add_rich(paragraph, text: str, size: float | None = None, bold: bool = False):
    """Add text with **bold**, `code` and [placeholder] (yellow) inline formatting."""
    for part in _INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            run = paragraph.add_run(part[2:-2])
            run.bold = True
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            run = paragraph.add_run(part[1:-1])
            run.italic = True
            run.bold = bold
        elif part.startswith("`") and part.endswith("`"):
            run = paragraph.add_run(part[1:-1])
            run.font.name = "Consolas"
            run.bold = bold
        elif part.startswith("[") and part.endswith("]") and len(part) > 2 and not part[1:-1].isdigit():
            run = paragraph.add_run(part)
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
            run.bold = bold
        else:
            run = paragraph.add_run(part)
            run.bold = bold
        if size:
            run.font.size = Pt(size)
    return paragraph


def para(doc, text: str = "", style: str | None = None, size: float | None = None,
         align=None, space_after: float = 6, bold: bool = False):
    p = doc.add_paragraph(style=style) if style else doc.add_paragraph()
    add_rich(p, text, size=size, bold=bold)
    p.paragraph_format.space_after = Pt(space_after)
    if align is not None:
        p.alignment = align
    return p


def bullets(doc, items: list[str], size: float | None = None):
    for item in items:
        p = doc.add_paragraph(style="List Bullet")
        add_rich(p, item, size=size)
        p.paragraph_format.space_after = Pt(2)


def placeholder(doc, text: str):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.font.highlight_color = WD_COLOR_INDEX.YELLOW
    run.italic = True
    return p


def shade(cell, fill: str):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def repeat_header(row):
    tr_pr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader")
    el.set(qn("w:val"), "true")
    tr_pr.append(el)


def table(doc, rows: list[list[str]], widths_cm: list[float], size: float = 8.5):
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            cell = t.cell(r, c)
            cell.width = Cm(widths_cm[c])
            cell.text = ""
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            add_rich(p, text, size=size, bold=(r == 0))
            if r == 0:
                shade(cell, "D9E2F3")
    repeat_header(t.rows[0])
    doc.add_paragraph().paragraph_format.space_after = Pt(2)
    return t


def figure(doc, path: Path, caption: str, width_cm: float = 16.5):
    doc.add_picture(str(path), width=Cm(width_cm))
    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap = para(doc, caption, size=9, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=10)
    for run in cap.runs:
        run.italic = True


def caption(doc, text: str):
    p = para(doc, text, size=9, space_after=3, bold=True)
    p.paragraph_format.keep_with_next = True


def code_block(doc, source: str, size: float = 7.5):
    for line in source.rstrip().splitlines():
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.left_indent = Cm(0.4)
        run = p.add_run(line if line else " ")
        run.font.name = "Consolas"
        run.font.size = Pt(size)
    doc.add_paragraph().paragraph_format.space_after = Pt(2)


def toc(doc):
    p = doc.add_paragraph()
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), 'TOC \\o "1-2" \\h \\z \\u')
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = "Right-click here and choose 'Update Field' to build the table of contents."
    run.append(text)
    fld.append(run)
    p._p.append(fld)


def pytest_summary() -> str:
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q"], cwd=PROJECT_ROOT, capture_output=True, text=True
    )
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    return lines[-1] if lines else "pytest did not run"


def setup(doc):
    section = doc.sections[0]
    section.page_height, section.page_width = Cm(29.7), Cm(21.0)
    section.orientation = WD_ORIENT.PORTRAIT
    for side in ("left_margin", "right_margin"):
        setattr(section, side, Cm(2.0))
    section.top_margin = section.bottom_margin = Cm(2.0)
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Calibri")
    for level, size in (("Heading 1", 16), ("Heading 2", 13), ("Heading 3", 11.5)):
        style = doc.styles[level]
        style.font.name = "Calibri"
        style.font.size = Pt(size)
        style.font.color.rgb = ACCENT
        style.paragraph_format.space_before = Pt(14 if level == "Heading 1" else 10)
        style.paragraph_format.space_after = Pt(6)
        style.paragraph_format.keep_with_next = True
    footer = section.footer.paragraphs[0]
    footer.text = "Conversational AI (S1-26_AIMLCZG521) - Assignment 1 Phase I - Personal Budget Assistant"
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for run in footer.runs:
        run.font.size = Pt(8)
        run.font.color.rgb = RGBColor(0x60, 0x60, 0x60)


# ---------------------------------------------------------------- sections
def cover(doc):
    for _ in range(3):
        doc.add_paragraph()
    para(doc, "Personal Budget Assistant", size=26, align=WD_ALIGN_PARAGRAPH.CENTER, bold=True,
         space_after=4)
    para(doc, "A Task-Oriented Conversational AI System - Phase I Technical Report", size=14,
         align=WD_ALIGN_PARAGRAPH.CENTER, space_after=18)
    para(doc, "Conversational AI (S1-26_AIMLCZG521) - Assignment 1", size=12,
         align=WD_ALIGN_PARAGRAPH.CENTER, space_after=2)
    para(doc, "Project #14 (Finance): Personal budget assistant - Group [Group No.]", size=12,
         align=WD_ALIGN_PARAGRAPH.CENTER, space_after=24)
    table(doc, [
        ["Member", "Name", "Registration No.", "Owned module"],
        ["Member 1", "NARESH KUMAR B", "2025AA05095", "M1 - Data layer and persistence"],
        ["Member 2", "CHETHAN S", "2025AA05407", "M2 - NLU and NLU evaluation"],
        ["Member 3", "CHARU SHUKLA", "2024AC05823", "M3 - Dialogue state and dialogue manager"],
        ["Member 4", "SUMUKH S", "2025AA05405", "M4 - Advisor, interface and end-to-end evaluation"],
    ], [2.2, 4.3, 3.3, 7.2], size=10)
    para(doc, f"GitHub repository: {REPO_URL} (tag `assignment-1`)", size=10,
         align=WD_ALIGN_PARAGRAPH.CENTER, space_after=2)
    para(doc, "Microsoft Stream video: [paste institutional Stream link]", size=10,
         align=WD_ALIGN_PARAGRAPH.CENTER, space_after=2)
    para(doc, f"Date: [submission date] (report generated {date.today().isoformat()})", size=10,
         align=WD_ALIGN_PARAGRAPH.CENTER)
    doc.add_page_break()


def abstract(doc, nlu_test, nlu_base, dlg, tests_line):
    doc.add_heading("Abstract", level=1)
    m = dlg["metrics"]
    para(doc, (
        "Many first-time earners never complete a monthly budget because forms ask for everything "
        "up front, categories get forgotten and numbers change. We built the Personal Budget "
        "Assistant, a task-oriented conversational system that collects synthetic income and "
        "expenses in free text, asks about missing essential categories, applies user corrections "
        "using conversational context, and ends with a summary and 50/30/20 recommendations with "
        "exact rupee amounts. The system is written from scratch in Python with no runtime "
        "dependencies: a rule-based NLU (11 intents; amount, category and profile extraction "
        "with Indian formats), a frame-based dialogue manager with an explicit pending-question "
        "state machine, a rule-based budget advisor, and atomic JSON session persistence behind a "
        "command-line interface. On a held-out set of 61 labelled utterances the NLU reaches "
        f"{nlu_test['intent_accuracy']:.1%} intent accuracy (baseline {nlu_base['intent_accuracy']:.1%}) "
        f"and {nlu_test['amount_accuracy']:.0%} amount accuracy. All {m['scenarios']} scripted "
        f"end-to-end scenarios pass ({m['turns']} turns: the five use cases plus negative and edge "
        f"cases), with a mean turn latency of {m['latency_ms']['mean']:.2f} ms. The automated test "
        f"suite reports: {tests_line}."
    ))


def section_problem(doc):
    doc.add_heading("1. Problem Definition", level=1)
    para(doc, "**Title and domain.** Personal Budget Assistant - personal finance (Appendix A, "
              "Finance #14: collect synthetic income and expenses, ask about missing categories, and "
              "revise the budget when amounts change).")
    para(doc, "**Real-world problem.** Budgeting tools ask users to fill in every field up front. "
              "Users forget whole categories (healthcare, savings), type amounts in inconsistent "
              "formats (\"Rs. 4,500\", \"45k\", \"1.2 lakh\") and abandon the budget when amounts change. "
              "The assistant replaces the form with a conversation that asks only for what is "
              "missing, applies corrections, and finishes with a complete budget and concrete next steps.")
    caption(doc, "Table 1. Target users")
    table(doc, md_table("use_cases.md", "User group"), [6.0, 11.0])
    para(doc, "**Expected benefits.** Completeness (all six essential categories are checked), low "
              "effort (free text with Indian number formats), correct revisions (old -> new values shown "
              "and logged) and an actionable outcome (summary plus recommendations with exact amounts).")
    para(doc, "**Boundaries.** Synthetic data only (3 profiles, 22 transactions); one amount per "
              "message; digits only; English only; educational rules of thumb, not personal financial "
              "advice; no external actions, credentials or PII.")


def section_requirements(doc, tests_line):
    doc.add_heading("2. Requirements and Objectives", level=1)
    caption(doc, "Table 2. Measurable objectives and Phase I results")
    rows = md_table("use_cases.md", "#")
    rows[-1][-1] = tests_line
    table(doc, rows, [0.9, 3.6, 5.3, 2.2, 5.0])
    caption(doc, "Table 3. Functional requirements")
    table(doc, md_table("use_cases.md", "ID"), [1.1, 9.4, 6.5])


def section_use_cases(doc):
    doc.add_heading("3. Five Use Cases", level=1)
    para(doc, "Each use case is executed automatically by `scripts/evaluate_dialogue.py`; full "
              "transcripts appear in Section 7.")
    caption(doc, "Table 4. Use cases with example input, expected behaviour, output and success criteria")
    table(doc, md_table_use_cases(), [1.0, 2.2, 3.6, 3.6, 3.3, 3.3], size=7.5)


def md_table_use_cases():
    # The use-case table is the second table whose first header is "ID".
    lines = (DOCS / "use_cases.md").read_text(encoding="utf-8").splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("| ID | Scenario"))
    rows = [_split_row(lines[start])]
    for ln in lines[start + 2:]:
        if not ln.startswith("|"):
            break
        rows.append(_split_row(ln))
    return rows


def section_architecture(doc):
    doc.add_heading("4. Architecture and Data Flow", level=1)
    para(doc, "The system has three layers: an interface (`src/cli.py`), a conversation core (the "
              "dialogue manager coordinating NLU, dialogue state and advisor) and a data layer "
              "(synthetic data loader and session persistence). Every box in Figure 1 is one Python "
              "module that we wrote.")
    figure(doc, FIG / "fig1_architecture.png", "Figure 1. High-level architecture and module boundaries.")
    doc.add_heading("4.1 User-to-response pipeline", level=2)
    figure(doc, FIG / "fig2_turn_pipeline.png", "Figure 2. The six stages of DialogueManager.handle() for one turn.")
    caption(doc, "Table 5. Pipeline stages")
    table(doc, md_table("architecture.md", "Stage"), [3.2, 9.0, 4.8])
    doc.add_heading("4.2 Dialogue state and context design", level=2)
    caption(doc, "Table 6. Fields of DialogueState (src/state.py)")
    table(doc, md_table("architecture.md", "Field"), [4.5, 12.5])
    figure(doc, FIG / "fig3_dialogue_states.png",
           "Figure 3. Pending-question state machine: grey = the bot asks, blue = the user answers.", 15.5)
    para(doc, "A single pending question plus `last_category` lets users answer out of order, "
              "correct earlier values and change topic, while the bot never traps them in a question. "
              "The state is JSON-serialisable; `src/persistence.py` writes it atomically with a schema "
              "version so a session (including an open question) can be resumed.")
    doc.add_heading("4.3 Data flow", level=2)
    bullets(doc, [
        "`budget_categories.json` gives canonical categories and 50 aliases, used by both the NLU and the data loader.",
        "`synthetic_transactions.csv` -> `load_transactions()` (normalises dates, amounts, categories) -> "
        "summed per category into the state on `Load profile`.",
        "User text -> `ParsedUtterance` -> policy -> state -> `BotReply(text, intent, action)` -> CLI.",
        "State -> `analyze_budget()` -> findings and recommendations -> `format_advice()`.",
        "State -> `sessions/<name>.json` (resume) and `exports/<name>.csv` (export).",
    ], size=10)
    doc.add_heading("4.4 Module interfaces", level=2)
    caption(doc, "Table 7. Module interface descriptions")
    table(doc, md_table("architecture.md", "Module"), [3.0, 8.6, 5.4], size=8)


def section_design(doc):
    doc.add_heading("5. Design Choices and Trade-offs", level=1)
    para(doc, "No hosted chatbot, framework or pre-trained model is used. Every component is "
              "original code, which keeps the behaviour deterministic, explainable and reproducible on "
              "BITS Prayogshala without API keys or downloads. Table 8 records each decision.")
    caption(doc, "Table 8. Technology decision table")
    table(doc, md_table("architecture.md", "Decision"), [2.6, 3.6, 3.4, 7.4], size=8)
    caption(doc, "Table 9. Error handling")
    table(doc, md_table("architecture.md", "Situation"), [5.5, 11.5])


def section_implementation(doc, tests_line):
    doc.add_heading("6. Implementation", level=1)
    para(doc, "**Startup.** `pip install -r requirements.txt` then `python -m src.cli` "
              "(options: `--session NAME` to auto-save and resume, `--debug` to print intent, action and "
              "state). Tests: `python -m pytest -v`. Evaluation: `python -m scripts.evaluate_nlu --split test` "
              f"and `python -m scripts.evaluate_dialogue`. Current test run: {tests_line}.")
    caption(doc, "Table 10. Source files and responsibilities")
    rows = [["File", "Lines", "Responsibility"]]
    for rel, desc in [
        ("src/data_loader.py", "Load, clean and validate synthetic transactions; category aliases"),
        ("src/persistence.py", "Atomic JSON sessions, schema check, CSV export"),
        ("src/nlu.py", "Preprocessing, ordered intent rules, amount/category/profile extraction"),
        ("src/state.py", "DialogueState, PendingAction, Turn; serialisation"),
        ("src/dialogue_manager.py", "Turn handling, pending-question resolver, policy, validation, responses"),
        ("src/advisor.py", "50/30/20 analysis and amount-based recommendations"),
        ("src/formatting.py", "Indian rupee formatting"),
        ("src/cli.py", "Command-line interface, sessions, export"),
    ]:
        n = len((PROJECT_ROOT / rel).read_text(encoding="utf-8").splitlines())
        rows.append([f"`{rel}`", str(n), desc])
    table(doc, rows, [4.6, 1.4, 11.0])
    doc.add_heading("6.1 Key code: resolving an answer to the open question", level=2)
    para(doc, "The extract below (from `DialogueManager._resolve_amount`) shows how context and "
              "corrections are handled. A message naming a different or unrecognised category, or a "
              "correction such as \"actually make it 18000\", is *not* treated as the answer. It falls "
              "through to normal handling, which corrects `last_category`.", size=10)
    code_block(doc, inspect.getsource(dialogue_manager.DialogueManager._resolve_amount))
    doc.add_heading("6.2 Key code: amount-based recommendations", level=2)
    para(doc, "`_cut_plan` turns a shortfall into concrete cuts from the largest discretionary "
              "categories first, and points to essential costs if wants are not enough.", size=10)
    code_block(doc, inspect.getsource(advisor._cut_plan))
    doc.add_heading("6.3 Screenshots (BITS Prayogshala)", level=2)
    for text in [
        "[Screenshot 1: Prayogshala terminal - cloned repository, git log --oneline -5, git tag]",
        "[Screenshot 2: python -m pytest -v - all tests passing]",
    ]:
        placeholder(doc, text)


def section_transcripts(doc, dlg):
    doc.add_heading("7. Conversation Transcripts", level=1)
    para(doc, "The transcripts below are real output of `python -m scripts.evaluate_dialogue`. "
              "The label after each reply is (NLU intent / dialogue action). Long help messages are "
              "shortened with '...'. Transcripts for all 13 scenarios are in `docs/transcripts.md`.")
    for scenario in dlg["scenarios"]:
        if not scenario["id"].startswith("UC"):
            continue
        doc.add_heading(f"{scenario['id']} - {scenario['title']} "
                        f"({'PASS' if scenario['passed'] else 'FAIL'})", level=2)
        para(doc, f"*Expected:* {scenario['expected_behaviour']}", size=9.5)
        lines = []
        for i, t in enumerate(scenario["turns"], 1):
            lines.append(f"[{i}] User: {t['user']}")
            bot = t["bot"]
            if bot.count("\n") > 6 and "You can tell me" in bot:
                bot = bot.split("You can tell me")[0] + "You can tell me things like ... (help list)"
            for j, bl in enumerate(bot.split("\n")):
                lines.append(("    Bot:  " if j == 0 else "          ") + bl)
            lines.append(f"          [{t['intent']} / {t['action']}]")
        code_block(doc, "\n".join(lines), size=7.5)
        fs = scenario["final_state"]
        para(doc, f"Final state: income {json.dumps(fs['income'])}; expenses {json.dumps(fs['expenses'])}"
                  + (f"; skipped: {', '.join(fs['skipped'])}" if fs["skipped"] else ""), size=9)
        placeholder(doc, f"[Screenshot: {scenario['id']} run live in python -m src.cli on Prayogshala]")


def section_testing(doc, nlu, dlg, tests_line):
    doc.add_heading("8. Testing and Evaluation Results", level=1)
    doc.add_heading("8.1 Metrics and justification", level=2)
    caption(doc, "Table 11. Evaluation metrics")
    table(doc, md_table("evaluation.md", "Level"), [1.8, 3.0, 6.0, 6.2], size=8)
    doc.add_heading("8.2 Procedure and reproducibility", level=2)
    env = dlg["environment"]
    bullets(doc, [
        "NLU: two hand-labelled sets of 61 utterances (dev, held-out test) covering all 11 intents. "
        "Baseline = NLU at commit `423dc8b`. Improvements were guided only by dev-set errors; the test "
        "set was evaluated once and never tuned on.",
        "Dialogue: 13 scripted conversations (61 turns). Each turn has an expected action and each "
        "scenario an expected final state. One untimed warm-up pass, then 5 timed repetitions, with a "
        "check that all repetitions give identical results.",
        "Latency: `time.perf_counter()` around `DialogueManager.handle()`, batch size 1, single thread, "
        "no model, no quantisation, no network.",
        f"Environment: Python {env['python']} ({env['implementation']}) on {env['platform']}, "
        f"{env['cpu_count']} logical CPUs; pytest 9.2.0; matplotlib 3.10.9 and python-docx 1.2.0 for "
        "figures and report only. Commands are listed in the README.",
    ], size=10)
    doc.add_heading("8.3 NLU results", level=2)
    figure(doc, FIG / "fig4_nlu_results.png", "Figure 4. NLU baseline vs final on the dev and held-out test sets.")
    caption(doc, "Table 12. NLU metrics")
    rows = [["Set", "Version", "Intent acc.", "Macro-F1", "Amount acc.", "Category acc.", "Full-frame acc."]]
    for split, label in (("dev", "baseline"), ("dev", "final"), ("test", "baseline"), ("test", "final")):
        r = nlu[(split, label)]
        name = "Dev (61)" if split == "dev" else "Test (61, held-out)"
        rows.append([name, label.capitalize(), f"{r['intent_accuracy']:.1%}", f"{r['intent_macro_f1']:.3f}",
                     f"{r['amount_accuracy']:.1%}", f"{r['category_accuracy']:.1%}", f"{r['frame_accuracy']:.1%}"])
    table(doc, rows, [3.3, 1.9, 2.2, 2.0, 2.4, 2.6, 2.6])
    errors = nlu[("test", "final")]["errors"]
    para(doc, f"Remaining held-out errors ({len(errors)}): " + "; ".join(
        f"\"{e['text']}\" ({e['gold_intent']} -> {e['pred_intent']})" if not e["intent_ok"]
        else f"\"{e['text']}\" (category {e['gold_category']} -> {e['pred_category']})"
        for e in errors) + ".", size=9)
    doc.add_heading("8.4 End-to-end dialogue results", level=2)
    m = dlg["metrics"]
    lat = m["latency_ms"]
    caption(doc, "Table 13. Dialogue metrics")
    table(doc, [
        ["Metric", "Value"],
        ["Scenarios passed", f"{m['scenarios_passed']}/{m['scenarios']} (use cases {m['use_case_pass_rate']:.0%})"],
        ["Task success rate (final state correct)", f"{m['task_success_rate']:.1%}"],
        ["Turn action accuracy", f"{m['turn_action_accuracy']:.1%} over {m['turns']} turns"],
        ["Average turns per scenario", str(m["avg_turns_per_scenario"])],
        ["Latency per turn: mean / median / p95 / max", f"{lat['mean']:.3f} / {lat['median']:.3f} / {lat['p95']:.3f} / {lat['max']:.3f} ms"],
        ["Std. dev. of per-repeat mean latency", f"{lat['run_mean_stdev']:.4f} ms ({lat['repeats']} repeats, {lat['timed_turns']} timed turns)"],
        ["Deterministic across repeats", str(m["deterministic_across_repeats"])],
        ["Automated test suite (pytest)", tests_line],
    ], [8.0, 9.0])
    doc.add_heading("8.5 Scenario test cases (expected vs actual)", level=2)
    para(doc, "A test passes only if every turn's action and the final state match. Tests UC1-UC5 "
              "are the use cases; NEG1-NEG4 are negative tests and EDGE1-EDGE4 edge-input tests.", size=10)
    caption(doc, "Table 14. Scenario test results")
    rows = [["ID", "Test", "Input (turns)", "Expected", "Actual", "Result"]]
    for s in dlg["scenarios"]:
        inputs = " -> ".join(
            "<600-char input>" if t["user"] == "LONG_INPUT_600" else (f"\"{t['user']}\"" if t["user"].strip() else "<empty>")
            for t in s["turns"])
        fs = s["final_state"]
        actual = (f"Actions: {', '.join(t['action'] for t in s['turns'])}. Final income {json.dumps(fs['income'])}, "
                  f"expenses {json.dumps(fs['expenses'])}" + (f", skipped: {', '.join(fs['skipped'])}" if fs["skipped"] else ""))
        rows.append([s["id"], s["title"], inputs, s["expected_behaviour"], actual, "PASS" if s["passed"] else "FAIL"])
    table(doc, rows, [1.2, 2.4, 3.9, 3.9, 4.4, 1.2], size=7)
    doc.add_heading("8.6 Defects found during testing", level=2)
    caption(doc, "Table 15. Defects and fixes")
    table(doc, md_table("evaluation.md", "Defect"), [6.5, 3.5, 7.0], size=8.5)
    for text in [
        "[Screenshot 8: python -m scripts.evaluate_nlu --split test on Prayogshala]",
        "[Screenshot 9: python -m scripts.evaluate_dialogue on Prayogshala (13/13 passed)]",
    ]:
        placeholder(doc, text)


def section_limitations(doc):
    doc.add_heading("9. Limitations", level=1)
    text = (DOCS / "evaluation.md").read_text(encoding="utf-8")
    block = text.split("## Current limitations (known constraints)")[1].split("## Proposed Phase II")[0]
    merged = []  # numbered items, with wrapped continuation lines joined
    for ln in block.strip().splitlines():
        if re.match(r"^\d+\.", ln.strip()):
            merged.append(re.sub(r"^\d+\.\s+", "", ln.strip()))
        elif merged and ln.strip():
            merged[-1] += " " + ln.strip()
    bullets(doc, merged, size=10)


def section_phase2(doc):
    doc.add_heading("10. Proposed Phase II Extension", level=1)
    text = (DOCS / "evaluation.md").read_text(encoding="utf-8")
    block = text.split("## Proposed Phase II extensions")[1]
    merged = []
    for ln in block.strip().splitlines():
        if ln.startswith("* "):
            merged.append(ln[2:].strip())
        elif merged and ln.strip():
            merged[-1] += " " + ln.strip()
    bullets(doc, merged, size=10)


def section_contribution(doc):
    doc.add_heading("11. Individual Contribution Matrix", level=1)
    para(doc, "Each member owns one module, committed from their own GitHub account (see "
              "`docs/contribution_matrix.md` for files, functions and tests). "
              "Fill in the yellow fields after pushing and recording.", size=10)
    caption(doc, "Table 16. Contribution matrix")
    table(doc, md_table("contribution_matrix.md", "Member"), [1.7, 1.9, 3.2, 2.2, 4.8, 3.2], size=8)
    caption(doc, "Table 17. Module ownership details")
    rows = md_table("contribution_matrix.md", "Module")
    table(doc, [[r[0], r[2], r[3], r[5]] for r in rows], [2.6, 4.2, 4.2, 6.0], size=7.5)


def section_links_ai_refs(doc):
    doc.add_heading("12. Links", level=1)
    bullets(doc, [
        f"GitHub repository: {REPO_URL} - Phase I tag `assignment-1`",
        "Microsoft Stream demonstration video: [paste link; verify faculty playback]",
    ], size=10)
    doc.add_heading("13. Disclosure of AI Assistance", level=1)
    para(doc, "[Team: edit this paragraph so it accurately describes how you used AI tools.] "
              "We used an AI coding assistant (Claude, Anthropic) during Phase I to help draft and "
              "review source code, tests, evaluation scripts, figures and documentation. All design "
              "decisions, code and results were reviewed, executed and tested by the team on our own "
              "machines and on BITS Prayogshala. Each member has studied, run and can explain and "
              "reproduce the module they present. All data is synthetic.", size=10)
    doc.add_heading("14. References", level=1)
    refs = [
        "BITS Pilani WILP. Conversational AI (S1-26_AIMLCZG521) course handout and Assignment 1 brief, 2026.",
        "D. Jurafsky and J. H. Martin. Speech and Language Processing, 3rd ed. draft, chapter "
        "\"Chatbots and Dialogue Systems\" (frame-based dialogue and slot filling).",
        "D. G. Bobrow, R. M. Kaplan, M. Kay, D. A. Norman, H. Thompson and T. Winograd. GUS, a "
        "frame-driven dialog system. Artificial Intelligence, 8(2):155-173, 1977.",
        "J. D. Williams, A. Raux and M. Henderson. The Dialog State Tracking Challenge Series: A "
        "Review. Dialogue & Discourse, 7(3):4-33, 2016.",
        "M. Sokolova and G. Lapalme. A systematic analysis of performance measures for "
        "classification tasks. Information Processing & Management, 45(4):427-437, 2009.",
        "E. Warren and A. W. Tyagi. All Your Worth: The Ultimate Lifetime Money Plan. Free Press, 2005 "
        "(50/30/20 budgeting guideline).",
        "U.S. Department of Housing and Urban Development. Housing cost burden: the 30%-of-income "
        "affordability guideline.",
        "Python Software Foundation. Python 3 documentation (re, dataclasses, json, csv, argparse). https://docs.python.org/3/",
        "pytest 9.2 documentation. https://docs.pytest.org/",
        "J. D. Hunter. Matplotlib: A 2D Graphics Environment. Computing in Science & Engineering, "
        "9(3):90-95, 2007.",
        "python-docx 1.2 documentation. https://python-docx.readthedocs.io/",
    ]
    for i, ref in enumerate(refs, 1):
        para(doc, f"[{i}] {ref}", size=9.5, space_after=3)


def main() -> None:
    nlu = {(s, l): load_json(f"nlu_{s}_{l}.json") for s in ("dev", "test") for l in ("baseline", "final")}
    dlg = load_json("dialogue_eval.json")
    tests_line = pytest_summary()

    doc = Document()
    setup(doc)
    cover(doc)
    doc.add_heading("Contents", level=1)
    toc(doc)
    doc.add_page_break()
    abstract(doc, nlu[("test", "final")], nlu[("test", "baseline")], dlg, tests_line)
    section_problem(doc)
    section_requirements(doc, tests_line)
    section_use_cases(doc)
    section_architecture(doc)
    section_design(doc)
    section_implementation(doc, tests_line)
    section_transcripts(doc, dlg)
    section_testing(doc, nlu, dlg, tests_line)
    section_limitations(doc)
    section_phase2(doc)
    section_contribution(doc)
    section_links_ai_refs(doc)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUT)
    print(f"wrote {OUT.relative_to(PROJECT_ROOT)} ({tests_line})")


if __name__ == "__main__":
    main()
