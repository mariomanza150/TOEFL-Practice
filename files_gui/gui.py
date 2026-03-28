"""
gui.py — Native desktop GUI for the Exam App.
Uses only tkinter + ttk (ships with Python on Windows, zero extra deps).

Run:
    python gui.py

Build to EXE:
    pyinstaller exam_app_gui.spec
"""
from __future__ import annotations

import json
import random
import secrets
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
import tkinter.messagebox as messagebox
import tkinter.simpledialog as simpledialog
from pathlib import Path
from tkinter import ttk
from typing import Any, Dict, List, Optional

# ── re-use all domain logic from app.py ─────────────────────────────────────
from app import (
    Exam, Question, Section, Macro,
    build_question_bank_from_exam,
    compute_study_suggestions,
    load_category_map,
    load_exam,
    load_exam_files,
    normalize_category,
    select_questions,
    _load_or_create_config,
    _write_json_atomic,
    _load_exam_raw,
    _list_sections,
    _find_question_ref,
    _find_question_location,
    _update_question_from_form,
    DATA_DIR,
)

# ── palette & sizing ─────────────────────────────────────────────────────────
BG       = "#0f1117"   # near-black background
SURFACE  = "#1a1d27"   # card / panel surface
SURFACE2 = "#22263a"   # slightly lighter panel
ACCENT   = "#5b6af0"   # indigo accent
ACCENT2  = "#7c8cf8"   # lighter accent (hover)
SUCCESS  = "#22c55e"
DANGER   = "#ef4444"
WARNING  = "#f59e0b"
TEXT     = "#e8eaf6"
SUBTEXT  = "#9095b0"
BORDER   = "#2d3155"

FONT_FAMILY = "Segoe UI"
MONO_FAMILY = "Consolas"

def _font(size: int = 11, weight: str = "normal") -> tuple:
    return (FONT_FAMILY, size, weight)


# ── helpers ──────────────────────────────────────────────────────────────────

def _scrollable_frame(parent, bg=SURFACE) -> tuple[tk.Canvas, ttk.Frame]:
    """Return (canvas, inner_frame). Attach canvas to parent and pack/grid it."""
    canvas = tk.Canvas(parent, bg=bg, highlightthickness=0, bd=0)
    sb = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
    inner = tk.Frame(canvas, bg=bg)
    inner_id = canvas.create_window((0, 0), window=inner, anchor="nw")

    def _on_configure(e):
        canvas.configure(scrollregion=canvas.bbox("all"))
        canvas.itemconfig(inner_id, width=canvas.winfo_width())

    inner.bind("<Configure>", _on_configure)
    canvas.bind("<Configure>", lambda e: canvas.itemconfig(inner_id, width=e.width))
    canvas.configure(yscrollcommand=sb.set)

    # Mouse-wheel scroll
    def _wheel(e):
        canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
    canvas.bind_all("<MouseWheel>", _wheel)

    canvas.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    return canvas, inner


def _badge(parent, text: str, color: str = ACCENT, fg: str = TEXT) -> tk.Label:
    return tk.Label(
        parent, text=text, bg=color, fg=fg,
        font=_font(9, "bold"), padx=8, pady=2,
        relief="flat", bd=0,
    )


class RoundedButton(tk.Canvas):
    """A canvas-drawn rounded-rectangle button."""
    def __init__(self, parent, text: str, command=None,
                 width=160, height=38, radius=8,
                 bg=ACCENT, fg=TEXT, hover_bg=ACCENT2,
                 font_size=11, font_weight="bold", **kw):
        super().__init__(parent, width=width, height=height,
                         bg=parent["bg"] if hasattr(parent, "__getitem__") else BG,
                         highlightthickness=0, bd=0, **kw)
        self._bg = bg
        self._hover = hover_bg
        self._fg = fg
        self._text = text
        self._cmd = command
        self._r = radius
        self._w = width
        self._h = height
        self._font = (FONT_FAMILY, font_size, font_weight)
        self._rect = None
        self._label_id = None
        self._draw(bg)
        self.bind("<Enter>", lambda e: self._draw(hover_bg))
        self.bind("<Leave>", lambda e: self._draw(bg))
        self.bind("<Button-1>", lambda e: self._click())

    def _rounded_rect(self, x1, y1, x2, y2, r, **kw):
        pts = [
            x1+r, y1, x2-r, y1, x2, y1,
            x2, y1+r, x2, y2-r, x2, y2,
            x2-r, y2, x1+r, y2, x1, y2,
            x1, y2-r, x1, y1+r, x1, y1,
        ]
        return self.create_polygon(pts, smooth=True, **kw)

    def _draw(self, color):
        self.delete("all")
        self._rect = self._rounded_rect(1, 1, self._w-1, self._h-1, self._r,
                                         fill=color, outline=color)
        self._label_id = self.create_text(
            self._w//2, self._h//2, text=self._text,
            fill=self._fg, font=self._font,
        )

    def _click(self):
        if self._cmd:
            self._cmd()

    def configure_text(self, text: str):
        self._text = text
        self._draw(self._bg)


# ═══════════════════════════════════════════════════════════════════════════════
# Main App Window
# ═══════════════════════════════════════════════════════════════════════════════

class ExamApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Exam App")
        self.geometry("1000x700")
        self.minsize(800, 560)
        self.configure(bg=BG)
        _load_or_create_config()  # ensure secret key exists

        # ttk style
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TScrollbar", background=SURFACE2, troughcolor=SURFACE,
                         arrowcolor=SUBTEXT, borderwidth=0)
        style.configure("TCombobox", fieldbackground=SURFACE2, background=SURFACE2,
                         foreground=TEXT, selectbackground=ACCENT)
        style.map("TCombobox", fieldbackground=[("readonly", SURFACE2)])

        self._admin_authenticated = False
        self._active_test: Optional[Dict[str, Any]] = None

        # Sidebar + content area
        self._sidebar = tk.Frame(self, bg=SURFACE, width=200)
        self._sidebar.pack(side="left", fill="y")
        self._sidebar.pack_propagate(False)

        self._content = tk.Frame(self, bg=BG)
        self._content.pack(side="left", fill="both", expand=True)

        self._build_sidebar()
        self.show_home()

    # ── sidebar ──────────────────────────────────────────────────────────────

    def _build_sidebar(self):
        # Logo
        logo = tk.Label(self._sidebar, text="📋 ExamApp",
                        bg=SURFACE, fg=TEXT, font=_font(14, "bold"),
                        pady=20)
        logo.pack(fill="x")

        tk.Frame(self._sidebar, bg=BORDER, height=1).pack(fill="x", padx=16)

        nav_items = [
            ("🏠  Home",       self.show_home),
            ("📚  Exams",      self.show_exams),
            ("⚙️  Admin",      self.show_admin),
        ]
        self._nav_buttons: List[tk.Label] = []
        for label, cmd in nav_items:
            btn = tk.Label(self._sidebar, text=label, bg=SURFACE, fg=SUBTEXT,
                           font=_font(11), anchor="w", padx=20, pady=12,
                           cursor="hand2")
            btn.pack(fill="x")
            btn.bind("<Enter>", lambda e, b=btn: b.configure(bg=SURFACE2, fg=TEXT))
            btn.bind("<Leave>", lambda e, b=btn: b.configure(bg=SURFACE, fg=SUBTEXT))
            btn.bind("<Button-1>", lambda e, c=cmd: c())
            self._nav_buttons.append(btn)

        # Version at bottom
        tk.Label(self._sidebar, text="v2.0 — GUI Edition",
                 bg=SURFACE, fg=BORDER, font=_font(8)).pack(side="bottom", pady=10)

    def _clear_content(self):
        for w in self._content.winfo_children():
            w.destroy()

    # ── page header ──────────────────────────────────────────────────────────

    def _page_header(self, title: str, subtitle: str = "") -> tk.Frame:
        hdr = tk.Frame(self._content, bg=BG)
        hdr.pack(fill="x", padx=32, pady=(28, 0))
        tk.Label(hdr, text=title, bg=BG, fg=TEXT,
                 font=_font(22, "bold")).pack(anchor="w")
        if subtitle:
            tk.Label(hdr, text=subtitle, bg=BG, fg=SUBTEXT,
                     font=_font(11)).pack(anchor="w", pady=(2, 0))
        tk.Frame(self._content, bg=BORDER, height=1).pack(fill="x", padx=32, pady=12)
        return hdr

    # ════════════════════════════════════════════════════════════════════════
    # HOME
    # ════════════════════════════════════════════════════════════════════════

    def show_home(self):
        self._clear_content()
        self._page_header("Welcome to ExamApp",
                          "Select an exam below to start a practice session.")

        exams = load_exam_files()
        outer = tk.Frame(self._content, bg=BG)
        outer.pack(fill="both", expand=True, padx=32, pady=8)

        if not exams:
            tk.Label(outer, text="No exams found in the data/ folder.\nUse Admin → Exams to create one.",
                     bg=BG, fg=SUBTEXT, font=_font(12), justify="center").pack(expand=True)
            return

        _, scroll = _scrollable_frame(outer, bg=BG)

        for code, path in exams.items():
            try:
                with path.open("r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue
            self._exam_card(scroll, data, code)

    def _exam_card(self, parent, data: dict, code: str):
        card = tk.Frame(parent, bg=SURFACE, relief="flat", bd=0)
        card.pack(fill="x", pady=6, padx=4, ipady=14, ipadx=16)

        tk.Label(card, text=data.get("exam_title", code), bg=SURFACE, fg=TEXT,
                 font=_font(13, "bold"), anchor="w").pack(fill="x", padx=16, pady=(10, 2))

        desc = data.get("description", "")
        if desc:
            tk.Label(card, text=desc, bg=SURFACE, fg=SUBTEXT,
                     font=_font(10), anchor="w", wraplength=600, justify="left"
                     ).pack(fill="x", padx=16)

        footer = tk.Frame(card, bg=SURFACE)
        footer.pack(fill="x", padx=16, pady=(8, 6))

        dur = data.get("total_duration_minutes", 60)
        _badge(footer, f"⏱ {dur} min").pack(side="left", padx=(0, 6))
        n_sections = len(data.get("sections", []))
        _badge(footer, f"📂 {n_sections} section(s)", SURFACE2, SUBTEXT).pack(side="left", padx=(0, 6))

        RoundedButton(footer, "Start →", command=lambda c=code: self.show_start(c),
                      width=110, height=32, font_size=10).pack(side="right")

    # ════════════════════════════════════════════════════════════════════════
    # EXAM LIST (nav)
    # ════════════════════════════════════════════════════════════════════════

    def show_exams(self):
        self.show_home()  # same view

    # ════════════════════════════════════════════════════════════════════════
    # START / CONFIGURE SESSION
    # ════════════════════════════════════════════════════════════════════════

    def show_start(self, exam_code: str):
        try:
            exam = load_exam(exam_code)
        except KeyError:
            messagebox.showerror("Not Found", f"Exam '{exam_code}' not found.")
            return

        self._clear_content()
        self._page_header(f"Configure Session", f"Exam: {exam.exam_title}")

        macros = load_category_map()
        bank = build_question_bank_from_exam(exam)
        categories = sorted({normalize_category(q.category) for q in bank})

        outer = tk.Frame(self._content, bg=BG)
        outer.pack(fill="both", expand=True, padx=40, pady=4)

        # ── Category macros ───────────────────────────────────────────────
        tk.Label(outer, text="Study Area", bg=BG, fg=SUBTEXT,
                 font=_font(9, "bold")).pack(anchor="w", pady=(8, 2))

        macro_var = tk.StringVar(value="all")
        macro_frame = tk.Frame(outer, bg=BG)
        macro_frame.pack(fill="x")

        tk.Radiobutton(macro_frame, text="All Categories", variable=macro_var, value="all",
                       bg=BG, fg=TEXT, selectcolor=ACCENT, activebackground=BG,
                       font=_font(11)).pack(anchor="w")
        for m in macros:
            tk.Radiobutton(macro_frame, text=m.name, variable=macro_var, value=m.id,
                           bg=BG, fg=TEXT, selectcolor=ACCENT, activebackground=BG,
                           font=_font(11)).pack(anchor="w")

        # ── Individual categories ─────────────────────────────────────────
        tk.Label(outer, text="Filter by Category (optional)",
                 bg=BG, fg=SUBTEXT, font=_font(9, "bold")).pack(anchor="w", pady=(16, 4))

        cat_vars: Dict[str, tk.BooleanVar] = {}
        cat_frame = tk.Frame(outer, bg=BG)
        cat_frame.pack(fill="x")
        cols = 3
        for i, cat in enumerate(categories):
            v = tk.BooleanVar(value=False)
            cat_vars[cat] = v
            cb = tk.Checkbutton(cat_frame, text=cat, variable=v,
                                 bg=BG, fg=TEXT, selectcolor=ACCENT,
                                 activebackground=BG, font=_font(10))
            cb.grid(row=i // cols, column=i % cols, sticky="w", padx=4, pady=1)

        # ── Question count ────────────────────────────────────────────────
        tk.Label(outer, text="Number of Questions", bg=BG, fg=SUBTEXT,
                 font=_font(9, "bold")).pack(anchor="w", pady=(16, 4))

        n_var = tk.IntVar(value=20)
        n_frame = tk.Frame(outer, bg=BG)
        n_frame.pack(anchor="w")
        for n in (10, 20, 30, 50):
            tk.Radiobutton(n_frame, text=str(n), variable=n_var, value=n,
                           bg=BG, fg=TEXT, selectcolor=ACCENT,
                           activebackground=BG, font=_font(11)).pack(side="left", padx=6)

        available_label = tk.Label(outer, text=f"{len(bank)} questions available",
                                   bg=BG, fg=SUBTEXT, font=_font(10))
        available_label.pack(anchor="w", pady=(4, 0))

        # ── Start button ──────────────────────────────────────────────────
        def _start():
            selected_cats = [cat for cat, v in cat_vars.items() if v.get()]
            picked = select_questions(
                bank=bank,
                macro_id=macro_var.get(),
                selected_categories=selected_cats,
                macros=macros,
                n=n_var.get(),
            )
            if not picked:
                messagebox.showwarning("No Questions",
                    "No questions match your filters. Try a broader selection.")
                return
            self._active_test = {
                "exam_code": exam.exam_code,
                "question_ids": [q.id for q in picked],
                "idx": 0,
                "answers": {},
                "started_at": time.time(),
            }
            self.show_take(exam_code)

        btn_frame = tk.Frame(outer, bg=BG)
        btn_frame.pack(anchor="w", pady=24)
        RoundedButton(btn_frame, "← Back", command=self.show_home,
                      bg=SURFACE2, hover_bg=BORDER, width=110, height=38).pack(side="left", padx=(0, 10))
        RoundedButton(btn_frame, "Start Session →", command=_start,
                      width=180, height=38).pack(side="left")

    # ════════════════════════════════════════════════════════════════════════
    # TAKE EXAM
    # ════════════════════════════════════════════════════════════════════════

    def show_take(self, exam_code: str):
        test = self._active_test
        if not test:
            self.show_home()
            return
        try:
            exam = load_exam(exam_code)
        except KeyError:
            messagebox.showerror("Error", "Exam not found.")
            self.show_home()
            return

        bank = {q.id: q for q in build_question_bank_from_exam(exam)}
        qids: List[str] = test["question_ids"]
        idx = test["idx"]
        q = bank.get(qids[idx])
        if not q:
            self.show_results(exam_code)
            return

        self._clear_content()

        # ── Progress bar ──────────────────────────────────────────────────
        prog_frame = tk.Frame(self._content, bg=BG)
        prog_frame.pack(fill="x", padx=32, pady=(20, 0))

        tk.Label(prog_frame,
                 text=f"Question {idx + 1} of {len(qids)}",
                 bg=BG, fg=SUBTEXT, font=_font(10)).pack(anchor="w")

        pct = (idx + 1) / len(qids)
        bar_bg = tk.Frame(prog_frame, bg=SURFACE2, height=6)
        bar_bg.pack(fill="x", pady=4)
        bar_bg.update_idletasks()
        bar_fill = tk.Frame(bar_bg, bg=ACCENT, height=6,
                            width=int(bar_bg.winfo_width() * pct))
        bar_fill.place(x=0, y=0)

        def _resize_bar(e):
            bar_fill.configure(width=int(e.width * pct))
        bar_bg.bind("<Configure>", _resize_bar)

        # ── Question text ─────────────────────────────────────────────────
        q_frame = tk.Frame(self._content, bg=SURFACE, relief="flat")
        q_frame.pack(fill="x", padx=32, pady=12, ipady=16, ipadx=20)

        cat_text = normalize_category(q.category)
        _badge(q_frame, cat_text).pack(anchor="w", padx=16, pady=(10, 4))

        tk.Label(q_frame, text=q.question_text,
                 bg=SURFACE, fg=TEXT,
                 font=_font(13), wraplength=820, justify="left",
                 anchor="w").pack(fill="x", padx=16, pady=(0, 12))

        # ── Answer choices ────────────────────────────────────────────────
        choice_var = tk.IntVar(value=test["answers"].get(q.id, -1))

        choices_frame = tk.Frame(self._content, bg=BG)
        choices_frame.pack(fill="x", padx=32)

        for i, choice_text in enumerate(q.choices):
            row = tk.Frame(choices_frame, bg=SURFACE2, relief="flat")
            row.pack(fill="x", pady=4, ipady=2)

            rb = tk.Radiobutton(
                row, text=f"  {chr(65+i)}.  {choice_text}",
                variable=choice_var, value=i,
                bg=SURFACE2, fg=TEXT, selectcolor=ACCENT,
                activebackground=SURFACE2, activeforeground=TEXT,
                font=_font(11), anchor="w", padx=12, pady=8,
                relief="flat", indicatoron=True,
            )
            rb.pack(fill="x")

        # ── Navigation ────────────────────────────────────────────────────
        nav = tk.Frame(self._content, bg=BG)
        nav.pack(fill="x", padx=32, pady=20)

        def _save_and_go(action: str):
            ans = choice_var.get()
            if ans >= 0:
                test["answers"][q.id] = ans
            if action == "prev":
                test["idx"] = max(0, idx - 1)
                self.show_take(exam_code)
            elif action == "next":
                test["idx"] = min(len(qids) - 1, idx + 1)
                self.show_take(exam_code)
            elif action == "submit":
                if messagebox.askyesno("Submit", "Submit your answers and see results?"):
                    self.show_results(exam_code)

        if idx > 0:
            RoundedButton(nav, "← Previous", command=lambda: _save_and_go("prev"),
                          bg=SURFACE2, hover_bg=BORDER, width=130, height=36).pack(side="left")

        if idx < len(qids) - 1:
            RoundedButton(nav, "Next →", command=lambda: _save_and_go("next"),
                          width=130, height=36).pack(side="right")
        else:
            RoundedButton(nav, "✔ Submit", command=lambda: _save_and_go("submit"),
                          bg=SUCCESS, hover_bg="#16a34a", width=130, height=36).pack(side="right")

        # Question jump strip
        jump_frame = tk.Frame(self._content, bg=BG)
        jump_frame.pack(fill="x", padx=32)
        tk.Label(jump_frame, text="Jump to:", bg=BG, fg=SUBTEXT, font=_font(9)).pack(side="left")
        for ji in range(len(qids)):
            answered = qids[ji] in test["answers"]
            is_current = ji == idx
            bg_c = ACCENT if is_current else (SUCCESS if answered else SURFACE2)
            fg_c = TEXT
            btn = tk.Label(jump_frame, text=str(ji+1), bg=bg_c, fg=fg_c,
                           font=_font(8, "bold"), width=3, pady=3,
                           cursor="hand2", relief="flat")
            btn.pack(side="left", padx=1)
            btn.bind("<Button-1>", lambda e, i=ji: self._jump_to(exam_code, i))

    def _jump_to(self, exam_code: str, idx: int):
        if self._active_test:
            self._active_test["idx"] = idx
            self.show_take(exam_code)

    # ════════════════════════════════════════════════════════════════════════
    # RESULTS
    # ════════════════════════════════════════════════════════════════════════

    def show_results(self, exam_code: str):
        test = self._active_test
        if not test:
            self.show_home()
            return
        try:
            exam = load_exam(exam_code)
        except KeyError:
            self.show_home()
            return

        bank = {q.id: q for q in build_question_bank_from_exam(exam)}
        qids = test["question_ids"]
        answers = test["answers"]

        detailed: List[Dict[str, Any]] = []
        total_pts = earned_pts = 0
        cat_totals: Dict[str, int] = {}
        cat_earned: Dict[str, int] = {}

        for qid in qids:
            q = bank.get(qid)
            if not q: continue
            total_pts += q.points
            user_choice = answers.get(q.id)
            is_correct = (q.correct_choice_index is not None
                          and user_choice == q.correct_choice_index)
            if is_correct: earned_pts += q.points
            cat = normalize_category(q.category)
            cat_totals[cat] = cat_totals.get(cat, 0) + 1
            if is_correct: cat_earned[cat] = cat_earned.get(cat, 0) + 1
            detailed.append({"question": q, "user_choice": user_choice,
                              "is_correct": is_correct, "category": cat})

        pct = (earned_pts / total_pts * 100) if total_pts else 0.0

        self._clear_content()
        self._page_header("Session Results", exam.exam_title)

        outer = tk.Frame(self._content, bg=BG)
        outer.pack(fill="both", expand=True)
        _, scroll = _scrollable_frame(outer, bg=BG)

        # ── Score banner ──────────────────────────────────────────────────
        banner = tk.Frame(scroll, bg=SURFACE, relief="flat")
        banner.pack(fill="x", padx=32, pady=(4, 12), ipady=20)

        score_color = SUCCESS if pct >= 70 else (WARNING if pct >= 50 else DANGER)
        tk.Label(banner, text=f"{pct:.1f}%", bg=SURFACE, fg=score_color,
                 font=(_font(48, "bold")[0], 48, "bold")).pack()
        tk.Label(banner, text=f"{earned_pts} / {total_pts} points · {len([d for d in detailed if d['is_correct']])} of {len(detailed)} correct",
                 bg=SURFACE, fg=SUBTEXT, font=_font(11)).pack()

        # ── Category breakdown ────────────────────────────────────────────
        if cat_totals:
            tk.Label(scroll, text="Category Breakdown", bg=BG, fg=TEXT,
                     font=_font(12, "bold")).pack(anchor="w", padx=32, pady=(8, 4))

            for cat, tot in sorted(cat_totals.items()):
                earn = cat_earned.get(cat, 0)
                acc = (earn / tot * 100) if tot else 0.0
                row = tk.Frame(scroll, bg=SURFACE)
                row.pack(fill="x", padx=32, pady=2, ipady=6)
                tk.Label(row, text=cat, bg=SURFACE, fg=TEXT,
                         font=_font(10), width=28, anchor="w").pack(side="left", padx=12)
                tk.Label(row, text=f"{earn}/{tot}  ({acc:.0f}%)",
                         bg=SURFACE, fg=SUCCESS if acc >= 70 else (WARNING if acc >= 50 else DANGER),
                         font=_font(10, "bold")).pack(side="right", padx=12)

        # ── Study suggestions ─────────────────────────────────────────────
        weakest = compute_study_suggestions(detailed)
        if weakest:
            tk.Label(scroll, text="📌 Study Suggestions", bg=BG, fg=TEXT,
                     font=_font(12, "bold")).pack(anchor="w", padx=32, pady=(12, 4))
            for s in weakest:
                tk.Label(scroll,
                         text=f"• {s['category']}  —  {s['acc']:.0f}% accuracy ({s['earned']}/{s['total']})",
                         bg=BG, fg=WARNING, font=_font(10)).pack(anchor="w", padx=40)

        # ── Question review ───────────────────────────────────────────────
        tk.Label(scroll, text="Question Review", bg=BG, fg=TEXT,
                 font=_font(12, "bold")).pack(anchor="w", padx=32, pady=(16, 4))

        for i, d in enumerate(detailed):
            q = d["question"]
            is_correct = d["is_correct"]
            user_choice = d["user_choice"]

            card_bg = SURFACE
            card = tk.Frame(scroll, bg=card_bg, relief="flat")
            card.pack(fill="x", padx=32, pady=4, ipady=8)

            # header row
            hdr = tk.Frame(card, bg=card_bg)
            hdr.pack(fill="x", padx=12, pady=(8, 2))
            icon = "✓" if is_correct else "✗"
            icon_color = SUCCESS if is_correct else DANGER
            tk.Label(hdr, text=f"{icon}  Q{i+1}", bg=card_bg, fg=icon_color,
                     font=_font(10, "bold")).pack(side="left")
            _badge(hdr, normalize_category(q.category), SURFACE2, SUBTEXT).pack(side="right")

            tk.Label(card, text=q.question_text, bg=card_bg, fg=TEXT,
                     font=_font(11), wraplength=780, justify="left", anchor="w"
                     ).pack(fill="x", padx=12, pady=(0, 6))

            for ci, choice in enumerate(q.choices):
                is_correct_choice = ci == q.correct_choice_index
                is_user_choice = ci == user_choice
                if is_correct_choice:
                    cfg = dict(bg="#163a26", fg=SUCCESS)
                    prefix = "✓ "
                elif is_user_choice and not is_correct_choice:
                    cfg = dict(bg="#3a1616", fg=DANGER)
                    prefix = "✗ "
                else:
                    cfg = dict(bg=card_bg, fg=SUBTEXT)
                    prefix = "   "
                tk.Label(card, text=f"  {prefix}{chr(65+ci)}. {choice}",
                         font=_font(10), anchor="w", **cfg
                         ).pack(fill="x", padx=12)

            if q.explanation:
                tk.Label(card, text=f"💡 {q.explanation}", bg=SURFACE2, fg=SUBTEXT,
                         font=_font(9), wraplength=780, justify="left", anchor="w",
                         pady=4).pack(fill="x", padx=12, pady=(4, 6))

        # ── Buttons ───────────────────────────────────────────────────────
        btn_frame = tk.Frame(scroll, bg=BG)
        btn_frame.pack(anchor="w", padx=32, pady=20)
        RoundedButton(btn_frame, "← Home", command=self._go_home_from_results,
                      bg=SURFACE2, hover_bg=BORDER, width=120, height=38).pack(side="left", padx=(0, 10))
        RoundedButton(btn_frame, "Retake →",
                      command=lambda: self.show_start(exam_code),
                      width=140, height=38).pack(side="left")

    def _go_home_from_results(self):
        self._active_test = None
        self.show_home()

    # ════════════════════════════════════════════════════════════════════════
    # ADMIN
    # ════════════════════════════════════════════════════════════════════════

    def show_admin(self):
        if not self._admin_authenticated:
            self._admin_login()
            return
        self._show_admin_dashboard()

    def _admin_login(self):
        self._clear_content()
        self._page_header("Admin Login", "Enter your admin password to continue.")

        import os, hmac
        admin_password = os.environ.get("ADMIN_PASSWORD") or "admin"

        frame = tk.Frame(self._content, bg=BG)
        frame.pack(expand=True)

        tk.Label(frame, text="Password", bg=BG, fg=SUBTEXT, font=_font(10)).pack(anchor="w")
        pw_var = tk.StringVar()
        entry = tk.Entry(frame, textvariable=pw_var, show="●",
                         bg=SURFACE2, fg=TEXT, insertbackground=TEXT,
                         font=_font(13), relief="flat", bd=8, width=28)
        entry.pack(pady=4)
        entry.focus()

        err_label = tk.Label(frame, text="", bg=BG, fg=DANGER, font=_font(10))
        err_label.pack()

        def _try_login(e=None):
            import hmac as _hmac
            pw = pw_var.get()
            if _hmac.compare_digest(pw, admin_password):
                self._admin_authenticated = True
                self._show_admin_dashboard()
            else:
                err_label.configure(text="Incorrect password.")
                pw_var.set("")

        entry.bind("<Return>", _try_login)
        RoundedButton(frame, "Log In", command=_try_login, width=160, height=38).pack(pady=12)

        if admin_password == "admin":
            tk.Label(frame, text="⚠ Default password 'admin' is in use.\nSet ADMIN_PASSWORD env var to change it.",
                     bg=BG, fg=WARNING, font=_font(9), justify="center").pack()

    def _show_admin_dashboard(self):
        self._clear_content()
        self._page_header("Admin Dashboard", "Manage exams and questions.")

        tabs = ttk.Notebook(self._content)
        tabs.pack(fill="both", expand=True, padx=24, pady=8)

        # Style the notebook
        style = ttk.Style()
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=SURFACE, foreground=SUBTEXT,
                        padding=[14, 8], font=_font(10))
        style.map("TNotebook.Tab",
                  background=[("selected", ACCENT)],
                  foreground=[("selected", TEXT)])

        exam_tab = tk.Frame(tabs, bg=BG)
        tabs.add(exam_tab, text="  Exams  ")
        self._build_exams_tab(exam_tab)

        # Logout button
        logout_frame = tk.Frame(self._content, bg=BG)
        logout_frame.pack(anchor="e", padx=32, pady=4)
        RoundedButton(logout_frame, "Log Out",
                      command=self._admin_logout,
                      bg=DANGER, hover_bg="#b91c1c",
                      width=110, height=32, font_size=10).pack()

    def _admin_logout(self):
        self._admin_authenticated = False
        self.show_home()

    def _build_exams_tab(self, parent):
        toolbar = tk.Frame(parent, bg=BG)
        toolbar.pack(fill="x", pady=8)
        RoundedButton(toolbar, "+ New Exam", command=self._admin_new_exam,
                      width=130, height=32, font_size=10).pack(side="left")

        exams = load_exam_files()
        if not exams:
            tk.Label(parent, text="No exams yet.", bg=BG, fg=SUBTEXT, font=_font(11)).pack(pady=20)
            return

        outer = tk.Frame(parent, bg=BG)
        outer.pack(fill="both", expand=True)
        _, scroll = _scrollable_frame(outer, bg=BG)

        for code, path in exams.items():
            try:
                with path.open("r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue
            self._admin_exam_row(scroll, code, data)

    def _admin_exam_row(self, parent, code: str, data: dict):
        row = tk.Frame(parent, bg=SURFACE)
        row.pack(fill="x", pady=4, ipady=8)

        tk.Label(row, text=data.get("exam_title", code), bg=SURFACE, fg=TEXT,
                 font=_font(11, "bold"), anchor="w").pack(side="left", padx=12)
        tk.Label(row, text=code, bg=SURFACE, fg=SUBTEXT,
                 font=_font(9), anchor="w").pack(side="left", padx=4)

        n_q = sum(len(s.get("questions", [])) for s in data.get("sections", []))
        _badge(row, f"{n_q} questions", SURFACE2, SUBTEXT).pack(side="left", padx=8)

        btn_frame = tk.Frame(row, bg=SURFACE)
        btn_frame.pack(side="right", padx=12)

        RoundedButton(btn_frame, "Questions",
                      command=lambda c=code: self._admin_question_list(c),
                      width=110, height=28, font_size=9).pack(side="left", padx=4)
        RoundedButton(btn_frame, "Delete",
                      command=lambda c=code, p=data.get("exam_title", code): self._admin_delete_exam(c, p),
                      bg=DANGER, hover_bg="#b91c1c",
                      width=80, height=28, font_size=9).pack(side="left")

    def _admin_new_exam(self):
        """Simple dialog to create a new exam."""
        win = tk.Toplevel(self)
        win.title("New Exam")
        win.geometry("460x320")
        win.configure(bg=BG)
        win.grab_set()

        fields = {}
        for label, key, default in [
            ("Exam Title *", "exam_title", ""),
            ("Exam Code *", "exam_code", ""),
            ("Description", "description", ""),
            ("Duration (minutes)", "total_duration_minutes", "60"),
        ]:
            tk.Label(win, text=label, bg=BG, fg=SUBTEXT, font=_font(9)).pack(anchor="w", padx=20, pady=(8, 0))
            var = tk.StringVar(value=default)
            tk.Entry(win, textvariable=var, bg=SURFACE2, fg=TEXT,
                     insertbackground=TEXT, font=_font(11), relief="flat", bd=6
                     ).pack(fill="x", padx=20)
            fields[key] = var

        err = tk.Label(win, text="", bg=BG, fg=DANGER, font=_font(9))
        err.pack()

        def _create():
            code = fields["exam_code"].get().strip()
            title = fields["exam_title"].get().strip()
            if not code or not title:
                err.configure(text="Exam code and title are required.")
                return
            path = DATA_DIR / f"{code}.json"
            if path.exists():
                err.configure(text=f"Exam '{code}' already exists.")
                return
            try:
                dur = int(fields["total_duration_minutes"].get().strip() or "60")
            except ValueError:
                dur = 60
            _write_json_atomic(path, {
                "exam_title": title, "exam_code": code,
                "description": fields["description"].get().strip(),
                "total_duration_minutes": dur,
                "sections": [{"id": "general", "name": "General", "description": "", "questions": []}],
                "passages": [],
            })
            win.destroy()
            self._show_admin_dashboard()

        RoundedButton(win, "Create Exam", command=_create, width=160, height=36).pack(pady=12)

    def _admin_delete_exam(self, code: str, title: str):
        if not messagebox.askyesno("Delete Exam",
                                    f"Permanently delete '{title}'?\nThis cannot be undone."):
            return
        path = load_exam_files().get(code)
        if path and path.exists():
            try: path.unlink()
            except OSError: pass
        self._show_admin_dashboard()

    # ── Question management ───────────────────────────────────────────────

    def _admin_question_list(self, exam_code: str):
        self._clear_content()
        try:
            path, data = _load_exam_raw(exam_code)
        except KeyError:
            messagebox.showerror("Error", "Exam not found.")
            return

        self._page_header(f"Questions — {data.get('exam_title', exam_code)}",
                          f"Code: {exam_code}")

        toolbar = tk.Frame(self._content, bg=BG)
        toolbar.pack(fill="x", padx=32, pady=4)
        RoundedButton(toolbar, "← Back", command=self._show_admin_dashboard,
                      bg=SURFACE2, hover_bg=BORDER, width=100, height=30, font_size=9
                      ).pack(side="left")
        RoundedButton(toolbar, "+ Add Question",
                      command=lambda: self._admin_edit_question(exam_code, None),
                      width=140, height=30, font_size=9).pack(side="left", padx=8)

        outer = tk.Frame(self._content, bg=BG)
        outer.pack(fill="both", expand=True, padx=32)
        _, scroll = _scrollable_frame(outer, bg=BG)

        rows = []
        for sid, sname, _qs, _idx, q in _iter_questions_with_section(data):
            if not isinstance(q, dict): continue
            rows.append((sid, sname, q))
        rows.sort(key=lambda r: (r[1], int(r[2].get("order") or 0)))

        if not rows:
            tk.Label(scroll, text="No questions yet.", bg=BG, fg=SUBTEXT, font=_font(11)).pack(pady=20)
            return

        for sid, sname, q in rows:
            self._admin_q_row(scroll, exam_code, sname, q)

    def _admin_q_row(self, parent, exam_code: str, section_name: str, q: dict):
        row = tk.Frame(parent, bg=SURFACE)
        row.pack(fill="x", pady=3, ipady=6)

        has_key = q.get("correct_choice_index") is not None
        _badge(row, "✓ keyed" if has_key else "⚠ no key",
               SUCCESS if has_key else WARNING, TEXT if has_key else BG
               ).pack(side="left", padx=(10, 6), pady=8)

        text_frame = tk.Frame(row, bg=SURFACE)
        text_frame.pack(side="left", fill="x", expand=True)
        qtext = (q.get("question_text") or "")[:80]
        tk.Label(text_frame, text=qtext + ("…" if len(q.get("question_text","")) > 80 else ""),
                 bg=SURFACE, fg=TEXT, font=_font(10), anchor="w").pack(anchor="w")
        tk.Label(text_frame, text=f"ID: {q.get('id','')}  ·  {section_name}  ·  {normalize_category(q.get('category'))}",
                 bg=SURFACE, fg=SUBTEXT, font=_font(8)).pack(anchor="w")

        btn_f = tk.Frame(row, bg=SURFACE)
        btn_f.pack(side="right", padx=8)
        qid = str(q.get("id", ""))
        RoundedButton(btn_f, "Edit",
                      command=lambda c=exam_code, i=qid: self._admin_edit_question(c, i),
                      width=70, height=26, font_size=9).pack(side="left", padx=2)
        RoundedButton(btn_f, "Del",
                      command=lambda c=exam_code, i=qid: self._admin_delete_question(c, i),
                      bg=DANGER, hover_bg="#b91c1c", width=50, height=26, font_size=9
                      ).pack(side="left")

    def _admin_edit_question(self, exam_code: str, question_id: Optional[str]):
        try:
            path, data = _load_exam_raw(exam_code)
        except KeyError:
            messagebox.showerror("Error", "Exam not found.")
            return

        sections = _list_sections(data)
        if not sections:
            messagebox.showerror("Error", "No sections in this exam. Add a section to the JSON first.")
            return

        is_new = question_id is None
        qref: Dict[str, Any] = {}
        selected_section_id = sections[0]["id"]

        if not is_new:
            loc = _find_question_location(data, question_id)
            if not loc:
                messagebox.showerror("Error", "Question not found.")
                return
            selected_section_id, _, _qs, _idx, qref = loc

        win = tk.Toplevel(self)
        win.title("New Question" if is_new else f"Edit Question {question_id}")
        win.geometry("560x660")
        win.configure(bg=BG)
        win.grab_set()

        outer_c = tk.Canvas(win, bg=BG, highlightthickness=0)
        sb = ttk.Scrollbar(win, orient="vertical", command=outer_c.yview)
        inner = tk.Frame(outer_c, bg=BG)
        inner_id = outer_c.create_window((0,0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: outer_c.configure(scrollregion=outer_c.bbox("all")))
        outer_c.bind("<Configure>", lambda e: outer_c.itemconfig(inner_id, width=e.width))
        outer_c.configure(yscrollcommand=sb.set)
        outer_c.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        def _lbl(text): tk.Label(inner, text=text, bg=BG, fg=SUBTEXT, font=_font(9)).pack(anchor="w", padx=20, pady=(10,0))
        def _entry(var, **kw): tk.Entry(inner, textvariable=var, bg=SURFACE2, fg=TEXT, insertbackground=TEXT, font=_font(11), relief="flat", bd=6, **kw).pack(fill="x", padx=20)

        _lbl("Section")
        section_var = tk.StringVar(value=selected_section_id)
        sec_names = [s["name"] for s in sections]
        sec_ids = [s["id"] for s in sections]
        combo = ttk.Combobox(inner, textvariable=section_var, values=sec_ids, state="readonly", font=_font(11))
        combo.pack(fill="x", padx=20)

        _lbl("Question ID *")
        id_var = tk.StringVar(value=str(qref.get("id", "")))
        _entry(id_var)

        _lbl("Order")
        order_var = tk.StringVar(value=str(qref.get("order", 0)))
        _entry(order_var)

        _lbl("Points")
        pts_var = tk.StringVar(value=str(qref.get("points", 1)))
        _entry(pts_var)

        _lbl("Category")
        cat_var = tk.StringVar(value=str(qref.get("category") or ""))
        _entry(cat_var)

        _lbl("Question Text *")
        qt_text = tk.Text(inner, bg=SURFACE2, fg=TEXT, insertbackground=TEXT,
                          font=_font(11), relief="flat", bd=6, height=4, wrap="word")
        qt_text.insert("1.0", qref.get("question_text", ""))
        qt_text.pack(fill="x", padx=20)

        _lbl("Answer Choices (one per line) *")
        choices_text = tk.Text(inner, bg=SURFACE2, fg=TEXT, insertbackground=TEXT,
                                font=_font(11), relief="flat", bd=6, height=5, wrap="word")
        choices_text.insert("1.0", "\n".join(qref.get("choices", [])))
        choices_text.pack(fill="x", padx=20)

        _lbl("Correct Choice Index (0 = first choice, blank = none)")
        ci_var = tk.StringVar(value="" if qref.get("correct_choice_index") is None
                              else str(qref.get("correct_choice_index")))
        _entry(ci_var)

        _lbl("Explanation (optional)")
        exp_text = tk.Text(inner, bg=SURFACE2, fg=TEXT, insertbackground=TEXT,
                            font=_font(11), relief="flat", bd=6, height=3, wrap="word")
        exp_text.insert("1.0", qref.get("explanation") or "")
        exp_text.pack(fill="x", padx=20)

        _lbl("Passage ID (optional)")
        pid_var = tk.StringVar(value=str(qref.get("passage_id") or ""))
        _entry(pid_var)

        err = tk.Label(inner, text="", bg=BG, fg=DANGER, font=_font(9))
        err.pack(padx=20)

        def _save():
            form = {
                "question_id": id_var.get(),
                "order": order_var.get(),
                "points": pts_var.get(),
                "category": cat_var.get(),
                "question_text": qt_text.get("1.0", "end-1c"),
                "choices_text": choices_text.get("1.0", "end-1c"),
                "correct_choice_index": ci_var.get(),
                "explanation": exp_text.get("1.0", "end-1c"),
                "passage_id": pid_var.get(),
            }
            try:
                _update_question_from_form(qref, form)  # type: ignore[arg-type]
            except Exception as e:
                err.configure(text=str(e))
                return

            if is_new:
                sid = section_var.get()
                target = next((s for s in data.get("sections",[]) if s.get("id")==sid), None)
                if not target:
                    err.configure(text="Section not found.")
                    return
                existing_id = id_var.get().strip()
                if _find_question_ref(data, existing_id):
                    err.configure(text=f"Question ID '{existing_id}' already exists.")
                    return
                target.setdefault("questions", []).append(qref)

            _write_json_atomic(path, data)
            win.destroy()
            self._admin_question_list(exam_code)

        RoundedButton(inner, "Save Question", command=_save, width=180, height=36).pack(pady=12)

    def _admin_delete_question(self, exam_code: str, question_id: str):
        if not messagebox.askyesno("Delete Question",
                                    f"Delete question '{question_id}'? This cannot be undone."):
            return
        try:
            path, data = _load_exam_raw(exam_code)
        except KeyError:
            return
        loc = _find_question_location(data, question_id)
        if loc:
            _, _, qs, idx, _ = loc
            try: qs.pop(idx)
            except IndexError: pass
            _write_json_atomic(path, data)
        self._admin_question_list(exam_code)


# ── entry point ──────────────────────────────────────────────────────────────

def main():
    app = ExamApp()
    app.mainloop()


if __name__ == "__main__":
    main()
