"""Modern CustomTkinter dictionary desktop application with offline pronunciation."""

from __future__ import annotations

import random
import threading
from pathlib import Path
from tkinter import filedialog
from typing import Sequence

import customtkinter as ctk

from .. import oxford as oxford_mod
from ..config import ALL_DATASETS, DATASET_DISPLAY_NAMES, PROJECT_ROOT, WORDLIST_DATASET
from ..favorites import UserStateStore
from ..index import VocabIndex
from ..learning import LearningStore, build_cloze_prompt, build_word_hint
from ..models import QuizQuestion, VocabEntry
from ..quiz import generate_quiz_questions
from ..repository import export_entries
from ..speech import SpeechEngine
from . import theme
from .learning_view import LearningView

PAGE_SIZE = 100
SPEED_OPTIONS = {
    "Chậm (0.75x)": 0.75,
    "Chuẩn (1.0x)": 1.0,
    "Nhanh (1.25x)": 1.25,
}
DATASET_FILTER_OPTIONS: list[tuple[str, str]] = [
    ("Tất cả (Anh–Việt)", "all_bilingual"),
    ("Tất cả (+ 85k từ Anh)", "all"),
    ("Essential 3000", "essential3000"),
    ("IELTS", "ielts"),
    ("TOEFL", "toefl"),
    ("TOEIC", "toeic"),
    ("Động từ BQT", "irregverbs"),
    ("Anh–Việt", "en-vi"),
    ("Việt–Anh", "vi-en"),
    ("Kho 85k từ Anh", WORDLIST_DATASET),
]


class DictionaryApp(ctk.CTk):
    """Desktop dictionary application for EnglishWords."""

    def __init__(
        self,
        base_dir: str | Path = PROJECT_ROOT,
        state_store: UserStateStore | None = None,
        speech_engine: SpeechEngine | None = None,
        learning_store: LearningStore | None = None,
    ) -> None:
        super().__init__()

        self.base_dir = Path(base_dir)
        self.user_state = state_store or UserStateStore()
        self.speech = speech_engine or SpeechEngine()
        self.learning = learning_store or LearningStore()

        ctk.set_appearance_mode(self.user_state.theme)
        ctk.set_default_color_theme("blue")

        self.title("EnglishWords — Từ điển Anh–Việt & Luyện từ vựng")
        self.geometry("1180x760")
        self.minsize(920, 620)
        self.configure(fg_color=theme.BG_MAIN)

        self._font = theme.font_family()
        self._mono = theme.mono_family()

        self.index = VocabIndex(base_dir=self.base_dir)
        self.index.ensure_fresh()
        self._total_indexed: int = self.index.total_count()

        self.current_view: str = "dictionary"
        self.filtered_entries: list[VocabEntry] = []
        self.total_matches: int = 0
        self.selected_entry: VocabEntry | None = None
        self.selected_index: int = -1
        self._search_after_id: str | None = None
        self._copy_after_id: str | None = None
        self._speech_status_label: ctk.CTkLabel | None = None
        self._row_buttons: list[ctk.CTkFrame] = []
        self._word_of_day: VocabEntry | None = self._pick_word_of_day()

        # Quiz session state
        self._quiz_questions: list[QuizQuestion] = []
        self._quiz_idx: int = 0
        self._quiz_score: int = 0
        self._quiz_missed: list[QuizQuestion] = []
        self._quiz_answered: bool = False
        self._quiz_revealed: bool = False
        self._quiz_mode_code: str = "mc"
        self._quiz_cloze_full: str = ""

        self._build_layout()
        self._bind_shortcuts()
        self.show_view("dictionary")
        self.refresh_results()

    def _pick_word_of_day(self) -> VocabEntry | None:
        return self.index.random_entry(
            datasets=("essential3000", "ielts", "toefl", "toeic"),
            require_phonetics=True,
        )

    def _build_layout(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Left sidebar
        self.sidebar = ctk.CTkFrame(
            self,
            width=220,
            corner_radius=0,
            fg_color=theme.BG_SIDEBAR,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_propagate(False)
        self.sidebar.grid_rowconfigure(6, weight=1)

        brand_box = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        brand_box.grid(row=0, column=0, padx=18, pady=(22, 16), sticky="ew")
        ctk.CTkLabel(
            brand_box,
            text="EnglishWords",
            font=(self._font, 20, "bold"),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        ).pack(fill="x")
        ctk.CTkLabel(
            brand_box,
            text=f"{self._total_indexed:,} mục từ · SQLite FTS5",
            font=(self._font, 12),
            text_color=theme.TEXT_MUTED,
            anchor="w",
        ).pack(fill="x", pady=(2, 0))

        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        nav_items = [
            ("dictionary", "🔍  Tra từ"),
            ("learning", "🎓  Học mỗi ngày"),
            ("favorites", "⭐  Yêu thích"),
            ("quiz", "🎯  Luyện tập"),
            ("stats", "📊  Thống kê"),
        ]
        for row_idx, (key, label) in enumerate(nav_items, start=1):
            btn = ctk.CTkButton(
                self.sidebar,
                text=label,
                anchor="w",
                height=40,
                corner_radius=10,
                font=(self._font, 14, "bold"),
                fg_color="transparent",
                text_color=theme.TEXT_SECONDARY,
                hover_color=theme.BG_HOVER,
                command=lambda k=key: self.show_view(k),
            )
            btn.grid(row=row_idx, column=0, padx=14, pady=4, sticky="ew")
            self.nav_buttons[key] = btn

        # Bottom sidebar settings
        controls = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        controls.grid(row=7, column=0, padx=16, pady=(8, 18), sticky="ew")

        ctk.CTkLabel(
            controls,
            text="Tốc độ đọc",
            font=(self._font, 12, "bold"),
            text_color=theme.TEXT_MUTED,
            anchor="w",
        ).pack(fill="x", pady=(0, 4))
        default_speed_label = next(
            (k for k, v in SPEED_OPTIONS.items() if abs(v - self.user_state.speech_speed) < 0.05),
            "Chuẩn (1.0x)",
        )
        self.speed_var = ctk.StringVar(value=default_speed_label)
        self.speed_menu = ctk.CTkOptionMenu(
            controls,
            values=list(SPEED_OPTIONS.keys()),
            variable=self.speed_var,
            height=32,
            font=(self._font, 12),
            command=self._on_speed_change,
        )
        self.speed_menu.pack(fill="x", pady=(0, 12))

        ctk.CTkLabel(
            controls,
            text="Giao diện",
            font=(self._font, 12, "bold"),
            text_color=theme.TEXT_MUTED,
            anchor="w",
        ).pack(fill="x", pady=(0, 4))
        self.theme_var = ctk.StringVar(value=self.user_state.theme)
        self.theme_menu = ctk.CTkSegmentedButton(
            controls,
            values=["System", "Light", "Dark"],
            variable=self.theme_var,
            font=(self._font, 11),
            command=self._on_theme_change,
        )
        self.theme_menu.pack(fill="x", pady=(0, 12))

        self.oxford_var = ctk.BooleanVar(value=self.user_state.prefer_oxford)
        self.oxford_switch = ctk.CTkSwitch(
            controls,
            text="Giọng chuẩn Oxford",
            variable=self.oxford_var,
            font=(self._font, 12),
            command=self._on_oxford_toggle,
        )
        self.oxford_switch.pack(fill="x")

        # Main workspace container
        self.content_area = ctk.CTkFrame(self, fg_color="transparent")
        self.content_area.grid(row=0, column=1, sticky="nsew", padx=18, pady=18)
        self.content_area.grid_columnconfigure(0, weight=1)
        self.content_area.grid_rowconfigure(0, weight=1)

        self.views: dict[str, ctk.CTkFrame] = {}
        self._build_dictionary_view()
        self.learning_view = LearningView(
            self.content_area,
            index=self.index,
            learning_store=self.learning,
            user_state=self.user_state,
            speak_fn=self._speak_entry,
            font_family=self._font,
            mono_family=self._mono,
        )
        self.views["learning"] = self.learning_view
        self._build_favorites_view()
        self._build_quiz_view()
        self._build_stats_view()

    def _build_dictionary_view(self) -> None:
        frame = ctk.CTkFrame(self.content_area, fg_color="transparent")
        frame.grid_columnconfigure(0, weight=0)
        frame.grid_columnconfigure(1, weight=1)
        frame.grid_rowconfigure(1, weight=1)
        self.views["dictionary"] = frame

        # Top search card
        search_bar = ctk.CTkFrame(
            frame,
            fg_color=theme.BG_CARD,
            corner_radius=14,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        search_bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 14))
        search_bar.grid_columnconfigure(0, weight=1)

        self.search_var = ctk.StringVar()
        self.search_entry = ctk.CTkEntry(
            search_bar,
            textvariable=self.search_var,
            placeholder_text="Nhập từ tiếng Anh hoặc nghĩa tiếng Việt... (⌘K / Ctrl+K)",
            height=42,
            border_width=0,
            fg_color="transparent",
            font=(self._font, 15),
        )
        self.search_entry.grid(row=0, column=0, padx=(14, 6), pady=8, sticky="ew")
        self.search_var.trace_add("write", lambda *_: self._schedule_search())

        self.clear_btn = ctk.CTkButton(
            search_bar,
            text="✕",
            width=32,
            height=32,
            corner_radius=8,
            fg_color="transparent",
            text_color=theme.TEXT_MUTED,
            hover_color=theme.BG_HOVER,
            command=self._clear_search,
        )
        self.clear_btn.grid(row=0, column=1, padx=4, pady=8)

        self.dataset_var = ctk.StringVar(value="Tất cả (Anh–Việt)")
        self.dataset_menu = ctk.CTkOptionMenu(
            search_bar,
            values=[label for label, _ in DATASET_FILTER_OPTIONS],
            variable=self.dataset_var,
            width=175,
            height=34,
            font=(self._font, 13),
            command=lambda _: self.refresh_results(),
        )
        self.dataset_menu.grid(row=0, column=2, padx=6, pady=8)

        self.exact_var = ctk.BooleanVar(value=False)
        self.exact_chk = ctk.CTkCheckBox(
            search_bar,
            text="Khớp chính xác",
            variable=self.exact_var,
            font=(self._font, 12),
            command=self.refresh_results,
        )
        self.exact_chk.grid(row=0, column=3, padx=(6, 10), pady=8)

        self.result_count_label = ctk.CTkLabel(
            search_bar,
            text="",
            font=(self._font, 12),
            text_color=theme.TEXT_MUTED,
        )
        self.result_count_label.grid(row=0, column=4, padx=(0, 14), pady=8)

        # Left list panel
        list_card = ctk.CTkFrame(
            frame,
            width=370,
            fg_color=theme.BG_CARD,
            corner_radius=14,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        list_card.grid(row=1, column=0, sticky="nsew", padx=(0, 14))
        list_card.grid_propagate(False)
        list_card.grid_columnconfigure(0, weight=1)
        list_card.grid_rowconfigure(1, weight=1)

        self.list_header_label = ctk.CTkLabel(
            list_card,
            text="Kết quả",
            font=(self._font, 12, "bold"),
            text_color=theme.TEXT_MUTED,
            anchor="w",
        )
        self.list_header_label.grid(row=0, column=0, padx=14, pady=(10, 4), sticky="ew")

        self.results_scroll = ctk.CTkScrollableFrame(
            list_card,
            fg_color="transparent",
            corner_radius=0,
        )
        self.results_scroll.grid(row=1, column=0, sticky="nsew", padx=6, pady=(0, 8))
        self.results_scroll.grid_columnconfigure(0, weight=1)

        # Right detail panel
        self.detail_scroll = ctk.CTkScrollableFrame(
            frame,
            fg_color=theme.BG_CARD,
            corner_radius=14,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        self.detail_scroll.grid(row=1, column=1, sticky="nsew")
        self.detail_scroll.grid_columnconfigure(0, weight=1)

    def _build_favorites_view(self) -> None:
        frame = ctk.CTkFrame(self.content_area, fg_color="transparent")
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(1, weight=1)
        self.views["favorites"] = frame

        header = ctk.CTkFrame(
            frame,
            fg_color=theme.BG_CARD,
            corner_radius=14,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        header.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        header.grid_columnconfigure(0, weight=1)

        self.fav_title_label = ctk.CTkLabel(
            header,
            text="Từ vựng yêu thích",
            font=(self._font, 18, "bold"),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        )
        self.fav_title_label.grid(row=0, column=0, padx=18, pady=14, sticky="w")

        self.fav_export_btn = ctk.CTkButton(
            header,
            text="📤 Xuất Anki / CSV",
            height=34,
            corner_radius=8,
            fg_color=theme.BG_CARD_ALT,
            text_color=theme.TEXT_PRIMARY,
            hover_color=theme.BG_HOVER,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
            font=(self._font, 13, "bold"),
            command=self._export_favorites,
        )
        self.fav_export_btn.grid(row=0, column=1, padx=(0, 8), pady=14)

        self.fav_quiz_btn = ctk.CTkButton(
            header,
            text="🎯 Luyện tập từ đã lưu",
            height=34,
            corner_radius=8,
            font=(self._font, 13, "bold"),
            command=self._start_favorites_quiz,
        )
        self.fav_quiz_btn.grid(row=0, column=2, padx=(0, 16), pady=14)

        self.favorites_scroll = ctk.CTkScrollableFrame(
            frame,
            fg_color=theme.BG_CARD,
            corner_radius=14,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        self.favorites_scroll.grid(row=1, column=0, sticky="nsew")
        self.favorites_scroll.grid_columnconfigure(0, weight=1)

    def _build_quiz_view(self) -> None:
        frame = ctk.CTkFrame(self.content_area, fg_color="transparent")
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(1, weight=1)
        self.views["quiz"] = frame

        setup = ctk.CTkFrame(
            frame,
            fg_color=theme.BG_CARD,
            corner_radius=14,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        setup.grid(row=0, column=0, sticky="ew", pady=(0, 14))

        quiz_datasets = [
            "Essential 3000",
            "IELTS",
            "TOEFL",
            "TOEIC",
            "Động từ BQT",
            "Anh–Việt",
            "⭐ Yêu thích",
        ]
        self.quiz_ds_var = ctk.StringVar(value="Essential 3000")
        ctk.CTkOptionMenu(
            setup,
            values=quiz_datasets,
            variable=self.quiz_ds_var,
            width=155,
            height=34,
            font=(self._font, 13),
        ).pack(side="left", padx=(14, 8), pady=12)

        self.quiz_mode_var = ctk.StringVar(value="Trắc nghiệm")
        ctk.CTkSegmentedButton(
            setup,
            values=["Trắc nghiệm", "Flashcard", "Nghe & Viết", "Điền từ"],
            variable=self.quiz_mode_var,
            font=(self._font, 12),
        ).pack(side="left", padx=6, pady=12)

        self.quiz_dir_var = ctk.StringVar(value="Anh → Việt")
        ctk.CTkSegmentedButton(
            setup,
            values=["Anh → Việt", "Việt → Anh"],
            variable=self.quiz_dir_var,
            font=(self._font, 12),
        ).pack(side="left", padx=6, pady=12)

        self.quiz_count_var = ctk.StringVar(value="10 câu")
        ctk.CTkOptionMenu(
            setup,
            values=["10 câu", "20 câu", "30 câu"],
            variable=self.quiz_count_var,
            width=95,
            height=34,
            font=(self._font, 13),
        ).pack(side="left", padx=6, pady=12)

        ctk.CTkButton(
            setup,
            text="Bắt đầu",
            width=100,
            height=34,
            corner_radius=8,
            font=(self._font, 13, "bold"),
            command=self._start_quiz,
        ).pack(side="right", padx=14, pady=12)

        self.quiz_stage = ctk.CTkScrollableFrame(
            frame,
            fg_color=theme.BG_CARD,
            corner_radius=14,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        self.quiz_stage.grid(row=1, column=0, sticky="nsew")
        self.quiz_stage.grid_columnconfigure(0, weight=1)
        self._render_quiz_idle()

    def _build_stats_view(self) -> None:
        frame = ctk.CTkFrame(self.content_area, fg_color="transparent")
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(1, weight=1)
        self.views["stats"] = frame

        self.stats_kpi_frame = ctk.CTkFrame(frame, fg_color="transparent")
        self.stats_kpi_frame.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        for col in range(4):
            self.stats_kpi_frame.grid_columnconfigure(col, weight=1)

        self.stats_scroll = ctk.CTkScrollableFrame(
            frame,
            fg_color=theme.BG_CARD,
            corner_radius=14,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        self.stats_scroll.grid(row=1, column=0, sticky="nsew")
        self.stats_scroll.grid_columnconfigure(0, weight=1)

    def _bind_shortcuts(self) -> None:
        self.bind("<Command-k>", lambda _e: self._focus_search())
        self.bind("<Control-k>", lambda _e: self._focus_search())
        self.bind("<Command-s>", lambda _e: self._toggle_current_favorite())
        self.bind("<Control-s>", lambda _e: self._toggle_current_favorite())
        self.bind("<Up>", lambda _e: self._move_selection(-1))
        self.bind("<Down>", lambda _e: self._move_selection(1))
        self.search_entry.bind("<Return>", lambda _e: self._speak_selected_default())

    def _focus_search(self) -> None:
        self.show_view("dictionary")
        self.search_entry.focus_set()

    def show_view(self, name: str) -> None:
        self.current_view = name
        for key, view in self.views.items():
            if key == name:
                view.grid(row=0, column=0, sticky="nsew")
            else:
                view.grid_forget()

        for key, btn in self.nav_buttons.items():
            if key == name:
                btn.configure(fg_color=theme.ACCENT, text_color="#FFFFFF")
            else:
                btn.configure(fg_color="transparent", text_color=theme.TEXT_SECONDARY)

        if name == "favorites":
            self._render_favorites_view()
        elif name == "learning":
            self.learning_view.refresh_dashboard()
        elif name == "stats":
            self._render_stats_view()

    def _on_speed_change(self, label: str) -> None:
        self.user_state.speech_speed = SPEED_OPTIONS.get(label, 1.0)
        self.user_state.save()

    def _on_theme_change(self, mode: str) -> None:
        self.user_state.theme = mode
        self.user_state.save()
        ctk.set_appearance_mode(mode)

    def _on_oxford_toggle(self) -> None:
        self.user_state.prefer_oxford = bool(self.oxford_var.get())
        self.user_state.save()

    def _schedule_search(self) -> None:
        if self._search_after_id is not None:
            self.after_cancel(self._search_after_id)
        self._search_after_id = self.after(120, self.refresh_results)

    def _clear_search(self) -> None:
        self.search_var.set("")
        self.refresh_results()
        self.search_entry.focus_set()

    def _selected_dataset_code(self) -> str:
        label = self.dataset_var.get()
        for disp, code in DATASET_FILTER_OPTIONS:
            if disp == label:
                return code
        return "all_bilingual"

    def _search_page(self, offset: int = 0) -> tuple[list[VocabEntry], int]:
        query = self.search_var.get().strip()
        ds_code = self._selected_dataset_code()
        exclude = (WORDLIST_DATASET,) if ds_code == "all_bilingual" else None
        dataset_arg = None if ds_code in ("all", "all_bilingual") else ds_code
        return self.index.search(
            query=query,
            dataset=dataset_arg,
            exclude_datasets=exclude,
            exact=self.exact_var.get(),
            limit=PAGE_SIZE,
            offset=offset,
        )

    def refresh_results(self) -> None:
        self._search_after_id = None
        query = self.search_var.get().strip()
        ds_code = self._selected_dataset_code()

        page, total = self._search_page(offset=0)
        self.total_matches = total

        if query:
            self.filtered_entries = page
            self.list_header_label.configure(text="Kết quả tìm kiếm")
        else:
            if ds_code in ("all", "all_bilingual") and self.user_state.history:
                by_word = self.index.get_by_words(self.user_state.history)
                recent = [
                    by_word[w.casefold()]
                    for w in self.user_state.history
                    if w.casefold() in by_word
                ]
                seen = {(e.word.casefold(), e.dataset, e.line_number) for e in recent}
                rest = [
                    e for e in page if (e.word.casefold(), e.dataset, e.line_number) not in seen
                ]
                self.filtered_entries = recent + rest
                self.list_header_label.configure(text="Lịch sử tra cứu & Từ vựng")
            else:
                self.filtered_entries = page
                self.list_header_label.configure(text="Danh sách từ vựng")

        self.result_count_label.configure(text=f"{self.total_matches:,} từ")
        self._render_results_list()
        if self.selected_entry is None:
            self._render_detail_panel(None)

    def _render_results_list(self) -> None:
        for child in self.results_scroll.winfo_children():
            child.destroy()
        self._row_buttons.clear()

        if not self.filtered_entries:
            ctk.CTkLabel(
                self.results_scroll,
                text="Không tìm thấy từ phù hợp.",
                font=(self._font, 13),
                text_color=theme.TEXT_MUTED,
            ).pack(pady=30)
            return

        to_show = self.filtered_entries
        for idx, entry in enumerate(to_show):
            is_selected = entry == self.selected_entry
            row_bg = theme.BG_SELECTED if is_selected else theme.BG_CARD_ALT
            row = ctk.CTkFrame(
                self.results_scroll,
                fg_color=row_bg,
                corner_radius=10,
                border_width=1,
                border_color=theme.ACCENT if is_selected else theme.BORDER_SUBTLE,
            )
            row.grid(row=idx, column=0, sticky="ew", padx=4, pady=3)
            row.grid_columnconfigure(0, weight=1)

            top = ctk.CTkFrame(row, fg_color="transparent")
            top.grid(row=0, column=0, sticky="ew", padx=10, pady=(6, 0))
            top.grid_columnconfigure(0, weight=1)

            w_lbl = ctk.CTkLabel(
                top,
                text=entry.word,
                font=(self._font, 14, "bold"),
                text_color="#FFFFFF" if is_selected else theme.TEXT_PRIMARY,
                anchor="w",
            )
            w_lbl.grid(row=0, column=0, sticky="w")

            ds_badge = ctk.CTkLabel(
                top,
                text=DATASET_DISPLAY_NAMES.get(entry.dataset, entry.dataset),
                font=(self._font, 10, "bold"),
                text_color="#E2E8F0" if is_selected else theme.TEXT_MUTED,
                anchor="e",
            )
            ds_badge.grid(row=0, column=1, sticky="e", padx=(6, 0))

            sub_parts = []
            if entry.phonetics_uk:
                sub_parts.append(entry.phonetics_uk)
            if entry.meaning:
                snippet = entry.meaning if len(entry.meaning) <= 44 else entry.meaning[:41] + "..."
                sub_parts.append(snippet)
            sub_lbl = ctk.CTkLabel(
                row,
                text=" · ".join(sub_parts),
                font=(self._font, 12),
                text_color="#DBEAFE" if is_selected else theme.TEXT_SECONDARY,
                anchor="w",
            )
            sub_lbl.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 6))

            for widget in (row, top, w_lbl, ds_badge, sub_lbl):
                widget.bind("<Button-1>", lambda _e, e=entry, i=idx: self.select_entry(e, i))
            self._row_buttons.append(row)

        if self.total_matches > len(self.filtered_entries):
            remaining = self.total_matches - len(self.filtered_entries)
            ctk.CTkButton(
                self.results_scroll,
                text=f"Hiển thị thêm (+{min(PAGE_SIZE, remaining)} / còn {remaining:,})",
                height=34,
                corner_radius=8,
                fg_color=theme.BG_HOVER,
                text_color=theme.TEXT_PRIMARY,
                hover_color=theme.BORDER_SUBTLE,
                command=self._load_more_results,
            ).grid(row=len(to_show), column=0, sticky="ew", padx=6, pady=8)

    def _load_more_results(self) -> None:
        next_page, total = self._search_page(offset=len(self.filtered_entries))
        self.total_matches = total
        self.filtered_entries.extend(next_page)
        self._render_results_list()

    def _move_selection(self, delta: int) -> None:
        if self.current_view != "dictionary" or not self.filtered_entries:
            return
        max_idx = len(self.filtered_entries) - 1
        if max_idx < 0:
            return
        next_idx = 0 if self.selected_index < 0 else max(0, min(max_idx, self.selected_index + delta))
        self.select_entry(self.filtered_entries[next_idx], next_idx, record_history=False)

    def select_entry(
        self,
        entry: VocabEntry,
        index: int = -1,
        record_history: bool = True,
    ) -> None:
        self.selected_entry = entry
        self.selected_index = index
        if record_history:
            self.user_state.add_history(entry.word)
        self._render_results_list()
        self._render_detail_panel(entry)

    def _schedule_speech_status(self, status: str, accent: str) -> None:
        accent_tag = accent.upper()
        messages = {
            "loading_oxford": f"⏳ Đang tải giọng chuẩn Oxford ({accent_tag})...",
            "oxford_cache": f"🔊 Giọng chuẩn Oxford ({accent_tag}) · Đã lưu cache",
            "oxford": f"🔊 Giọng chuẩn Oxford ({accent_tag})",
            "tts": f"🔊 Giọng hệ thống ({accent_tag})",
        }
        msg = messages.get(status, "")
        try:
            self.after(0, lambda m=msg: self._set_speech_status(m))
        except Exception:
            pass

    def _set_speech_status(self, message: str) -> None:
        if self._speech_status_label is not None and self._speech_status_label.winfo_exists():
            self._speech_status_label.configure(text=message)

    def _speak_entry(self, entry: VocabEntry, accent: str) -> None:
        text = entry.word
        if entry.dataset == "vi-en" and accent != "vi":
            # In vi-en, `word` is Vietnamese and `meaning` is English
            text = entry.meaning
        self.speech.speak(
            text,
            accent=accent,
            speed=self.user_state.speech_speed,
            prefer_oxford=self.user_state.prefer_oxford,
            on_status=lambda st, acc=accent: self._schedule_speech_status(st, acc),
        )

    def _speak_selected_default(self) -> None:
        if self.selected_entry is not None:
            accent = "vi" if self.selected_entry.dataset == "vi-en" else "us"
            self._speak_entry(self.selected_entry, accent)
        elif self.filtered_entries:
            self.select_entry(self.filtered_entries[0], 0)
            self._speak_entry(self.filtered_entries[0], "us")

    def _toggle_current_favorite(self) -> None:
        if self.selected_entry is not None:
            self.user_state.toggle_favorite(self.selected_entry.word)
            self._render_detail_panel(self.selected_entry)

    def _toggle_srs_enroll(self, entry: VocabEntry) -> None:
        if not self.learning.is_enrolled(entry.word):
            self.learning.enroll(entry.word, dataset=entry.dataset)
        else:
            self.learning.record_review(entry.word, 4, dataset=entry.dataset)
        self._render_detail_panel(entry)

    def _save_entry_note(
        self,
        entry: VocabEntry,
        var: ctk.StringVar,
        status_label: ctk.CTkLabel,
    ) -> None:
        self.learning.set_note(entry.word, var.get())
        status_label.configure(text="Đã lưu ghi chú!")
        self.after(
            1800,
            lambda: status_label.configure(text="") if status_label.winfo_exists() else None,
        )

    def _copy_entry(self, entry: VocabEntry, status_label: ctk.CTkLabel) -> None:
        parts = [entry.word]
        if entry.phonetics:
            parts.append(entry.phonetics)
        if entry.extra:
            parts.append(f"({entry.extra})")
        text = f"{' '.join(parts)} — {entry.meaning}"
        self.clipboard_clear()
        self.clipboard_append(text)
        status_label.configure(text="Đã sao chép vào clipboard!")
        if self._copy_after_id is not None:
            self.after_cancel(self._copy_after_id)
        self._copy_after_id = self.after(1800, lambda: status_label.configure(text=""))

    def _render_detail_panel(self, entry: VocabEntry | None) -> None:
        for child in self.detail_scroll.winfo_children():
            child.destroy()

        if entry is None:
            welcome = ctk.CTkFrame(self.detail_scroll, fg_color="transparent")
            welcome.grid(row=0, column=0, sticky="nsew", padx=28, pady=32)

            ctk.CTkLabel(
                welcome,
                text="Chào mừng đến với EnglishWords",
                font=(self._font, 22, "bold"),
                text_color=theme.TEXT_PRIMARY,
                anchor="w",
            ).pack(fill="x")
            ctk.CTkLabel(
                welcome,
                text=(
                    "Chọn một từ ở danh sách bên trái hoặc gõ vào ô tìm kiếm phía trên.\n"
                    "Phím tắt: ⌘K / Ctrl+K tìm nhanh · ↑/↓ di chuyển · Enter phát âm · ⌘S lưu từ."
                ),
                font=(self._font, 13),
                text_color=theme.TEXT_SECONDARY,
                justify="left",
                anchor="w",
            ).pack(fill="x", pady=(8, 22))

            if self._word_of_day is not None:
                wotd = self._word_of_day
                card = ctk.CTkFrame(
                    welcome,
                    fg_color=theme.BG_CARD_ALT,
                    corner_radius=12,
                    border_width=1,
                    border_color=theme.BORDER_SUBTLE,
                )
                card.pack(fill="x")
                ctk.CTkLabel(
                    card,
                    text="✨ GỢI Ý HÔM NAY",
                    font=(self._font, 11, "bold"),
                    text_color=theme.ACCENT,
                    anchor="w",
                ).pack(fill="x", padx=16, pady=(14, 4))
                ctk.CTkLabel(
                    card,
                    text=f"{wotd.word}   {wotd.phonetics}",
                    font=(self._font, 20, "bold"),
                    text_color=theme.TEXT_PRIMARY,
                    anchor="w",
                ).pack(fill="x", padx=16)
                ctk.CTkLabel(
                    card,
                    text=wotd.meaning,
                    font=(self._font, 14),
                    text_color=theme.TEXT_SECONDARY,
                    wraplength=520,
                    justify="left",
                    anchor="w",
                ).pack(fill="x", padx=16, pady=(4, 12))

                btns = ctk.CTkFrame(card, fg_color="transparent")
                btns.pack(fill="x", padx=16, pady=(0, 14))
                ctk.CTkButton(
                    btns,
                    text="🔊 UK",
                    width=88,
                    height=32,
                    command=lambda w=wotd: self._speak_entry(w, "uk"),
                ).pack(side="left", padx=(0, 6))
                ctk.CTkButton(
                    btns,
                    text="🔊 US",
                    width=88,
                    height=32,
                    fg_color=theme.BG_CARD,
                    text_color=theme.TEXT_PRIMARY,
                    hover_color=theme.BG_HOVER,
                    border_width=1,
                    border_color=theme.BORDER_SUBTLE,
                    command=lambda w=wotd: self._speak_entry(w, "us"),
                ).pack(side="left", padx=(0, 8))
                ctk.CTkButton(
                    btns,
                    text="Xem chi tiết",
                    width=110,
                    height=32,
                    fg_color=theme.BG_HOVER,
                    text_color=theme.TEXT_PRIMARY,
                    hover_color=theme.BORDER_SUBTLE,
                    command=lambda w=wotd: self.select_entry(w),
                ).pack(side="left", padx=(0, 8))
                ctk.CTkButton(
                    btns,
                    text="🎲 Từ khác",
                    width=100,
                    height=32,
                    fg_color="transparent",
                    border_width=1,
                    border_color=theme.BORDER_SUBTLE,
                    text_color=theme.TEXT_SECONDARY,
                    hover_color=theme.BG_HOVER,
                    command=self._refresh_word_of_day,
                ).pack(side="left")
            return

        container = ctk.CTkFrame(self.detail_scroll, fg_color="transparent")
        container.grid(row=0, column=0, sticky="nsew", padx=24, pady=22)
        container.grid_columnconfigure(0, weight=1)

        # Badges row
        badges = ctk.CTkFrame(container, fg_color="transparent")
        badges.pack(fill="x", pady=(0, 8))
        bg_c, fg_c = theme.DATASET_BADGE_COLORS.get(
            entry.dataset, (theme.BG_CARD_ALT, theme.TEXT_PRIMARY)
        )
        ctk.CTkLabel(
            badges,
            text=DATASET_DISPLAY_NAMES.get(entry.dataset, entry.dataset),
            font=(self._font, 11, "bold"),
            fg_color=bg_c,
            text_color=fg_c,
            corner_radius=8,
            padx=10,
            pady=3,
        ).pack(side="left", padx=(0, 8))

        if entry.category:
            ctk.CTkLabel(
                badges,
                text=entry.category,
                font=(self._font, 11),
                fg_color=theme.BG_CARD_ALT,
                text_color=theme.TEXT_SECONDARY,
                corner_radius=8,
                padx=10,
                pady=3,
            ).pack(side="left", padx=(0, 8))

        if entry.pos:
            ctk.CTkLabel(
                badges,
                text=entry.pos,
                font=(self._font, 11, "italic"),
                fg_color=theme.BG_CARD_ALT,
                text_color=theme.TEXT_SECONDARY,
                corner_radius=8,
                padx=10,
                pady=3,
            ).pack(side="left", padx=(0, 8))

        if entry.cefr:
            ctk.CTkLabel(
                badges,
                text=entry.cefr,
                font=(self._font, 11, "bold"),
                fg_color=theme.SUCCESS_BG,
                text_color=theme.SUCCESS,
                corner_radius=8,
                padx=10,
                pady=3,
            ).pack(side="left")

        # Word header
        ctk.CTkLabel(
            container,
            text=entry.word,
            font=(self._font, 30, "bold"),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
            wraplength=580,
            justify="left",
        ).pack(fill="x", pady=(2, 4))

        if entry.inflections:
            ctk.CTkLabel(
                container,
                text=entry.inflections,
                font=(self._font, 12, "italic"),
                text_color=theme.TEXT_MUTED,
                anchor="w",
                wraplength=580,
                justify="left",
            ).pack(fill="x", pady=(0, 8))
        else:
            ctk.CTkFrame(container, height=6, fg_color="transparent").pack(fill="x")

        # Action bar: Pronunciation + Favorite + Copy
        actions = ctk.CTkFrame(container, fg_color="transparent")
        actions.pack(fill="x", pady=(0, 14))

        if entry.dataset == "vi-en":
            ctk.CTkButton(
                actions,
                text="🔊 Đọc tiếng Việt",
                height=36,
                corner_radius=10,
                font=(self._font, 13, "bold"),
                command=lambda e=entry: self._speak_entry(e, "vi"),
            ).pack(side="left", padx=(0, 8))
            ctk.CTkButton(
                actions,
                text="🔊 Đọc tiếng Anh",
                height=36,
                corner_radius=10,
                font=(self._font, 13, "bold"),
                fg_color=theme.BG_CARD_ALT,
                text_color=theme.TEXT_PRIMARY,
                hover_color=theme.BG_HOVER,
                border_width=1,
                border_color=theme.BORDER_SUBTLE,
                command=lambda e=entry: self._speak_entry(e, "us"),
            ).pack(side="left", padx=(0, 8))
        else:
            uk_text = f"🔊 UK  {entry.phonetics_uk}" if entry.phonetics_uk else "🔊 UK"
            us_text = f"🔊 US  {entry.phonetics_us}" if entry.phonetics_us else "🔊 US"
            ctk.CTkButton(
                actions,
                text=uk_text,
                height=36,
                corner_radius=10,
                font=(self._mono, 12, "bold"),
                command=lambda e=entry: self._speak_entry(e, "uk"),
            ).pack(side="left", padx=(0, 8))
            ctk.CTkButton(
                actions,
                text=us_text,
                height=36,
                corner_radius=10,
                font=(self._mono, 12, "bold"),
                fg_color=theme.BG_CARD_ALT,
                text_color=theme.TEXT_PRIMARY,
                hover_color=theme.BG_HOVER,
                border_width=1,
                border_color=theme.BORDER_SUBTLE,
                command=lambda e=entry: self._speak_entry(e, "us"),
            ).pack(side="left", padx=(0, 8))

        is_fav = self.user_state.is_favorite(entry.word)
        ctk.CTkButton(
            actions,
            text="★ Đã lưu" if is_fav else "☆ Lưu từ",
            height=36,
            width=105,
            corner_radius=10,
            font=(self._font, 13, "bold"),
            fg_color=theme.AMBER_BG if is_fav else theme.BG_CARD_ALT,
            text_color=theme.AMBER if is_fav else theme.TEXT_PRIMARY,
            hover_color=theme.BG_HOVER,
            border_width=1,
            border_color=theme.AMBER if is_fav else theme.BORDER_SUBTLE,
            command=self._toggle_current_favorite,
        ).pack(side="left", padx=(0, 8))

        srs_card = self.learning.get_card(entry.word)
        srs_label = (
            f"✓ SRS ({srs_card.mastery})" if srs_card is not None else "🎓 Học SRS"
        )
        ctk.CTkButton(
            actions,
            text=srs_label,
            height=36,
            width=110,
            corner_radius=10,
            font=(self._font, 12, "bold"),
            fg_color=theme.SUCCESS_BG if srs_card is not None else theme.BG_CARD_ALT,
            text_color=theme.SUCCESS if srs_card is not None else theme.TEXT_PRIMARY,
            hover_color=theme.BG_HOVER,
            border_width=1,
            border_color=theme.SUCCESS if srs_card is not None else theme.BORDER_SUBTLE,
            command=lambda e=entry: self._toggle_srs_enroll(e),
        ).pack(side="left", padx=(0, 8))

        status_row = ctk.CTkFrame(container, fg_color="transparent")
        status_row.pack(fill="x", pady=(0, 6))
        self._speech_status_label = ctk.CTkLabel(
            status_row,
            text="",
            font=(self._font, 12),
            text_color=theme.TEXT_MUTED,
            anchor="w",
        )
        self._speech_status_label.pack(side="left")
        copy_status = ctk.CTkLabel(
            status_row,
            text="",
            font=(self._font, 12),
            text_color=theme.SUCCESS,
            anchor="e",
        )
        copy_status.pack(side="right")
        ctk.CTkButton(
            actions,
            text="📋 Sao chép",
            height=36,
            width=105,
            corner_radius=10,
            font=(self._font, 13),
            fg_color="transparent",
            text_color=theme.TEXT_SECONDARY,
            hover_color=theme.BG_HOVER,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
            command=lambda e=entry, lbl=copy_status: self._copy_entry(e, lbl),
        ).pack(side="left")

        # Irregular verb conjugation card
        if entry.extra:
            forms_card = ctk.CTkFrame(
                container,
                fg_color=theme.BG_CARD_ALT,
                corner_radius=12,
                border_width=1,
                border_color=theme.BORDER_SUBTLE,
            )
            forms_card.pack(fill="x", pady=(0, 14))
            ctk.CTkLabel(
                forms_card,
                text="CHIA ĐỘNG TỪ BẤT QUY TẮC",
                font=(self._font, 11, "bold"),
                text_color=theme.TEXT_MUTED,
                anchor="w",
            ).pack(fill="x", padx=16, pady=(12, 4))
            ctk.CTkLabel(
                forms_card,
                text=f"V1: {entry.word}   →   {entry.extra.replace(' | ', '   →   ')}",
                font=(self._mono, 14, "bold"),
                text_color=theme.TEXT_PRIMARY,
                anchor="w",
                wraplength=560,
            ).pack(fill="x", padx=16, pady=(0, 12))

        # Meaning card
        meaning_card = ctk.CTkFrame(
            container,
            fg_color=theme.BG_CARD_ALT,
            corner_radius=12,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        meaning_card.pack(fill="x", pady=(0, 16))
        ctk.CTkLabel(
            meaning_card,
            text="NGHĨA TIẾNG VIỆT" if entry.dataset != "vi-en" else "NGHĨA TIẾNG ANH",
            font=(self._font, 11, "bold"),
            text_color=theme.TEXT_MUTED,
            anchor="w",
        ).pack(fill="x", padx=16, pady=(12, 6))
        ctk.CTkLabel(
            meaning_card,
            text=entry.meaning,
            font=(self._font, 17),
            text_color=theme.TEXT_PRIMARY,
            wraplength=580,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 16))

        # Oxford Senses & Examples card
        if entry.senses:
            ox_card = ctk.CTkFrame(
                container,
                fg_color=theme.BG_CARD_ALT,
                corner_radius=12,
                border_width=1,
                border_color=theme.BORDER_SUBTLE,
            )
            ox_card.pack(fill="x", pady=(0, 16))
            ctk.CTkLabel(
                ox_card,
                text=f"ĐỊNH NGHĨA & VÍ DỤ OXFORD ({len(entry.senses)})",
                font=(self._font, 11, "bold"),
                text_color=theme.ACCENT,
                anchor="w",
            ).pack(fill="x", padx=16, pady=(12, 8))

            for idx, sense in enumerate(entry.senses):
                if not isinstance(sense, dict):
                    continue
                s_num = sense.get("num", idx + 1)
                s_cefr = str(sense.get("cefr") or "").strip()
                s_labels = str(sense.get("labels") or "").strip()
                s_def = str(sense.get("definition") or "").strip()
                s_examples = sense.get("examples") or []

                meta_bits = [f"{s_num}."]
                if s_cefr:
                    meta_bits.append(f"[{s_cefr}]")
                if s_labels:
                    meta_bits.append(s_labels)
                header_prefix = " ".join(meta_bits)

                ctk.CTkLabel(
                    ox_card,
                    text=f"{header_prefix} {s_def}".strip(),
                    font=(self._font, 14, "bold"),
                    text_color=theme.TEXT_PRIMARY,
                    wraplength=580,
                    justify="left",
                    anchor="w",
                ).pack(fill="x", padx=16, pady=(4, 4))

                if isinstance(s_examples, list):
                    for ex in s_examples:
                        ctk.CTkLabel(
                            ox_card,
                            text=f"• {ex}",
                            font=(self._font, 13, "italic"),
                            text_color=theme.TEXT_SECONDARY,
                            wraplength=560,
                            justify="left",
                            anchor="w",
                        ).pack(fill="x", padx=(28, 16), pady=(0, 3))

                if idx < len(entry.senses) - 1:
                    ctk.CTkFrame(
                        ox_card, height=1, fg_color=theme.BORDER_SUBTLE
                    ).pack(fill="x", padx=16, pady=8)

            ctk.CTkFrame(ox_card, height=10, fg_color="transparent").pack(fill="x")
        elif entry.dataset != "vi-en":
            fetch_btn = ctk.CTkButton(
                container,
                text="✨ Tải nghĩa & ví dụ chi tiết từ Oxford",
                height=34,
                corner_radius=10,
                font=(self._font, 13, "bold"),
                fg_color=theme.BG_CARD_ALT,
                text_color=theme.ACCENT,
                hover_color=theme.BG_HOVER,
                border_width=1,
                border_color=theme.BORDER_SUBTLE,
            )
            fetch_btn.configure(
                command=lambda e=entry, b=fetch_btn: self._fetch_oxford_details(e, b)
            )
            fetch_btn.pack(anchor="w", pady=(0, 16))

        # Personal note card
        note_card = ctk.CTkFrame(
            container,
            fg_color=theme.BG_CARD_ALT,
            corner_radius=12,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        note_card.pack(fill="x", pady=(0, 16))
        note_top = ctk.CTkFrame(note_card, fg_color="transparent")
        note_top.pack(fill="x", padx=16, pady=(10, 4))
        ctk.CTkLabel(
            note_top,
            text="📝 GHI CHÚ CÁ NHÂN",
            font=(self._font, 11, "bold"),
            text_color=theme.TEXT_MUTED,
            anchor="w",
        ).pack(side="left")
        note_status = ctk.CTkLabel(
            note_top,
            text="",
            font=(self._font, 11),
            text_color=theme.SUCCESS,
            anchor="e",
        )
        note_status.pack(side="right")

        note_row = ctk.CTkFrame(note_card, fg_color="transparent")
        note_row.pack(fill="x", padx=16, pady=(0, 12))
        note_var = ctk.StringVar(value=self.learning.get_note(entry.word))
        note_entry = ctk.CTkEntry(
            note_row,
            textvariable=note_var,
            placeholder_text="Thêm mẹo nhớ, ngữ cảnh hoặc ví dụ riêng...",
            height=34,
            font=(self._font, 13),
        )
        note_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkButton(
            note_row,
            text="Lưu",
            width=72,
            height=34,
            font=(self._font, 12, "bold"),
            command=lambda e=entry, v=note_var, st=note_status: self._save_entry_note(e, v, st),
        ).pack(side="right")

        # Related meanings across other datasets
        related = self.index.find_related(
            entry.word, exclude_dataset=entry.dataset, limit=8
        )
        if related:
            ctk.CTkLabel(
                container,
                text=f"NGHĨA Ở BỘ TỪ KHÁC ({len(related)})",
                font=(self._font, 11, "bold"),
                text_color=theme.TEXT_MUTED,
                anchor="w",
            ).pack(fill="x", pady=(4, 8))
            for rel in related[:8]:
                rel_card = ctk.CTkFrame(
                    container,
                    fg_color=theme.BG_CARD_ALT,
                    corner_radius=10,
                    border_width=1,
                    border_color=theme.BORDER_SUBTLE,
                )
                rel_card.pack(fill="x", pady=4)
                rel_top = ctk.CTkFrame(rel_card, fg_color="transparent")
                rel_top.pack(fill="x", padx=14, pady=(8, 2))
                ds_lbl = DATASET_DISPLAY_NAMES.get(rel.dataset, rel.dataset)
                extra_txt = f" · {rel.phonetics}" if rel.phonetics else ""
                ctk.CTkLabel(
                    rel_top,
                    text=f"{ds_lbl}{extra_txt}",
                    font=(self._font, 12, "bold"),
                    text_color=theme.ACCENT,
                    anchor="w",
                ).pack(side="left")
                ctk.CTkButton(
                    rel_top,
                    text="Mở",
                    width=54,
                    height=24,
                    corner_radius=6,
                    font=(self._font, 11),
                    fg_color="transparent",
                    border_width=1,
                    border_color=theme.BORDER_SUBTLE,
                    text_color=theme.TEXT_SECONDARY,
                    hover_color=theme.BG_HOVER,
                    command=lambda r=rel: self.select_entry(r),
                ).pack(side="right")
                ctk.CTkLabel(
                    rel_card,
                    text=rel.meaning,
                    font=(self._font, 13),
                    text_color=theme.TEXT_PRIMARY,
                    wraplength=560,
                    justify="left",
                    anchor="w",
                ).pack(fill="x", padx=14, pady=(0, 10))

    def _refresh_word_of_day(self) -> None:
        self._word_of_day = self._pick_word_of_day()
        self._render_detail_panel(None)

    def _fetch_oxford_details(self, entry: VocabEntry, btn: ctk.CTkButton) -> None:
        btn.configure(state="disabled", text="⏳ Đang tải từ Oxford...")

        def _worker() -> None:
            data = oxford_mod.fetch_oxford_entry(entry.word)
            if data is None:
                self.after(0, lambda: self._on_oxford_fetch_done(entry, None, btn))
                return
            enriched, _ = oxford_mod.save_single_enriched_entry(
                entry, data, base_dir=self.base_dir
            )
            self.after(0, lambda: self._on_oxford_fetch_done(entry, enriched, btn))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_oxford_fetch_done(
        self,
        original: VocabEntry,
        enriched: VocabEntry | None,
        btn: ctk.CTkButton,
    ) -> None:
        if enriched is None:
            if btn.winfo_exists():
                btn.configure(state="normal", text="Không tìm thấy trên Oxford (Thử lại)")
            return
        self.index.upsert_enriched_entry(enriched)
        if self.selected_entry and self.selected_entry.word.casefold() == original.word.casefold():
            self.selected_entry = enriched
            self._render_detail_panel(enriched)

    def _render_favorites_view(self) -> None:
        for child in self.favorites_scroll.winfo_children():
            child.destroy()

        fav_words = self.user_state.favorites
        self.fav_title_label.configure(text=f"Từ vựng yêu thích ({len(fav_words)})")

        if not fav_words:
            ctk.CTkLabel(
                self.favorites_scroll,
                text="Chưa có từ nào được lưu. Hãy nhấn '☆ Lưu từ' khi tra từ điển!",
                font=(self._font, 14),
                text_color=theme.TEXT_MUTED,
            ).pack(pady=40)
            return

        fav_map = self.index.get_by_words(fav_words)
        for idx, word in enumerate(fav_words):
            entry = fav_map.get(word.casefold())
            row = ctk.CTkFrame(
                self.favorites_scroll,
                fg_color=theme.BG_CARD_ALT,
                corner_radius=10,
                border_width=1,
                border_color=theme.BORDER_SUBTLE,
            )
            row.grid(row=idx, column=0, sticky="ew", padx=12, pady=5)
            row.grid_columnconfigure(0, weight=1)

            title = f"{word}" + (f"   {entry.phonetics}" if entry and entry.phonetics else "")
            ctk.CTkLabel(
                row,
                text=title,
                font=(self._font, 15, "bold"),
                text_color=theme.TEXT_PRIMARY,
                anchor="w",
            ).grid(row=0, column=0, padx=14, pady=(10, 2), sticky="w")

            meaning = entry.meaning if entry else "(Không tìm thấy trong dữ liệu hiện tại)"
            ctk.CTkLabel(
                row,
                text=meaning,
                font=(self._font, 13),
                text_color=theme.TEXT_SECONDARY,
                anchor="w",
                wraplength=600,
                justify="left",
            ).grid(row=1, column=0, padx=14, pady=(0, 10), sticky="w")

            btn_box = ctk.CTkFrame(row, fg_color="transparent")
            btn_box.grid(row=0, column=1, rowspan=2, padx=12, pady=8)
            ctk.CTkButton(
                btn_box,
                text="🔊 UK",
                width=52,
                height=32,
                command=lambda w=word: self.speech.speak(
                    w,
                    accent="uk",
                    speed=self.user_state.speech_speed,
                    prefer_oxford=self.user_state.prefer_oxford,
                ),
            ).pack(side="left", padx=3)
            ctk.CTkButton(
                btn_box,
                text="🔊 US",
                width=52,
                height=32,
                fg_color=theme.BG_CARD,
                text_color=theme.TEXT_PRIMARY,
                hover_color=theme.BG_HOVER,
                border_width=1,
                border_color=theme.BORDER_SUBTLE,
                command=lambda w=word: self.speech.speak(
                    w,
                    accent="us",
                    speed=self.user_state.speech_speed,
                    prefer_oxford=self.user_state.prefer_oxford,
                ),
            ).pack(side="left", padx=3)
            if entry is not None:
                ctk.CTkButton(
                    btn_box,
                    text="Xem",
                    width=60,
                    height=32,
                    fg_color=theme.BG_HOVER,
                    text_color=theme.TEXT_PRIMARY,
                    hover_color=theme.BORDER_SUBTLE,
                    command=lambda e=entry: self._open_from_favorites(e),
                ).pack(side="left", padx=4)
            ctk.CTkButton(
                btn_box,
                text="✕",
                width=36,
                height=32,
                fg_color="transparent",
                border_width=1,
                border_color=theme.BORDER_SUBTLE,
                text_color=theme.DANGER,
                hover_color=theme.DANGER_BG,
                command=lambda w=word: self._remove_favorite(w),
            ).pack(side="left", padx=4)

    def _open_from_favorites(self, entry: VocabEntry) -> None:
        self.show_view("dictionary")
        self.select_entry(entry)

    def _remove_favorite(self, word: str) -> None:
        self.user_state.toggle_favorite(word)
        self._render_favorites_view()

    def _start_favorites_quiz(self) -> None:
        self.quiz_ds_var.set("⭐ Yêu thích")
        self.show_view("quiz")
        self._start_quiz()

    def _export_favorites(self) -> None:
        fav_words = self.user_state.favorites
        if not fav_words:
            return
        file_path = filedialog.asksaveasfilename(
            title="Xuất danh sách từ yêu thích",
            defaultextension=".txt",
            filetypes=[
                ("Anki Deck (.txt)", "*.txt"),
                ("CSV (.csv)", "*.csv"),
                ("JSON (.json)", "*.json"),
            ],
        )
        if not file_path:
            return
        by_word = self.index.get_by_words(fav_words)
        entries = [
            by_word[w.casefold()]
            for w in fav_words
            if w.casefold() in by_word
        ]
        if not entries:
            return
        ext = Path(file_path).suffix.lower()
        fmt = "csv" if ext == ".csv" else "json" if ext == ".json" else "anki"
        export_entries(entries, file_path, fmt, dedupe=True)

    def _resolve_quiz_pool(self) -> list[VocabEntry]:
        label = self.quiz_ds_var.get()
        if label == "⭐ Yêu thích":
            return self.index.sample_entries(words=self.user_state.favorites, limit=200)
        for disp, code in DATASET_FILTER_OPTIONS:
            if disp == label:
                return self.index.sample_entries(dataset=code, limit=300)
        return self.index.sample_entries(limit=300)

    def _render_quiz_idle(self) -> None:
        for child in self.quiz_stage.winfo_children():
            child.destroy()
        ctk.CTkLabel(
            self.quiz_stage,
            text="Chọn bộ từ, chế độ và nhấn 'Bắt đầu' để luyện tập từ vựng!",
            font=(self._font, 15),
            text_color=theme.TEXT_MUTED,
        ).pack(pady=60)

    def _start_quiz(self) -> None:
        pool = self._resolve_quiz_pool()
        count = int(self.quiz_count_var.get().split()[0])
        mode_label = self.quiz_mode_var.get()
        mode_map = {
            "Trắc nghiệm": "mc",
            "Flashcard": "flashcard",
            "Nghe & Viết": "dictation",
            "Điền từ": "cloze",
        }
        self._quiz_mode_code = mode_map.get(mode_label, "mc")
        gen_mode = "mc" if self._quiz_mode_code == "mc" else "flashcard"
        direction = (
            "vi-en"
            if self._quiz_mode_code in ("dictation", "cloze")
            else ("en-vi" if self.quiz_dir_var.get() == "Anh → Việt" else "vi-en")
        )

        questions = generate_quiz_questions(pool, count=count, mode=gen_mode, direction=direction)
        if not questions:
            for child in self.quiz_stage.winfo_children():
                child.destroy()
            ctk.CTkLabel(
                self.quiz_stage,
                text="Không có đủ từ vựng trong bộ đã chọn (hãy lưu ít nhất 1 từ nếu chọn Yêu thích).",
                font=(self._font, 14),
                text_color=theme.DANGER,
            ).pack(pady=50)
            return

        self._quiz_questions = questions
        self._quiz_idx = 0
        self._quiz_score = 0
        self._quiz_missed = []
        self._quiz_answered = False
        self._quiz_revealed = False
        self._render_quiz_question()

    def _render_quiz_question(self) -> None:
        for child in self.quiz_stage.winfo_children():
            child.destroy()

        if self._quiz_idx >= len(self._quiz_questions):
            self._render_quiz_summary()
            return

        q = self._quiz_questions[self._quiz_idx]
        total = len(self._quiz_questions)
        wrap = ctk.CTkFrame(self.quiz_stage, fg_color="transparent")
        wrap.grid(row=0, column=0, sticky="nsew", padx=28, pady=24)
        wrap.grid_columnconfigure(0, weight=1)

        # Progress bar + score
        top = ctk.CTkFrame(wrap, fg_color="transparent")
        top.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(
            top,
            text=f"Câu {self._quiz_idx + 1} / {total}",
            font=(self._font, 13, "bold"),
            text_color=theme.TEXT_SECONDARY,
        ).pack(side="left")
        ctk.CTkLabel(
            top,
            text=f"Điểm: {self._quiz_score}",
            font=(self._font, 13, "bold"),
            text_color=theme.ACCENT,
        ).pack(side="right")

        bar = ctk.CTkProgressBar(wrap, height=8)
        bar.pack(fill="x", pady=(0, 20))
        bar.set((self._quiz_idx + 1) / total)

        # Prompt card
        prompt_card = ctk.CTkFrame(
            wrap,
            fg_color=theme.BG_CARD_ALT,
            corner_radius=12,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        prompt_card.pack(fill="x", pady=(0, 18))

        self._quiz_cloze_full = ""
        if self._quiz_mode_code == "dictation":
            prompt_title = "Nghe phát âm và gõ lại từ tiếng Anh:"
            sub_hint = f"Nghĩa: {q.entry.meaning}"
        elif self._quiz_mode_code == "cloze":
            masked, full_ex = build_cloze_prompt(q.entry)
            self._quiz_cloze_full = full_ex
            if masked:
                prompt_title = masked
                sub_hint = f"Nghĩa: {q.entry.meaning}"
            else:
                prompt_title = q.entry.meaning
                sub_hint = f"Gợi ý: {build_word_hint(q.entry.word)}"
        else:
            prompt_title = q.prompt
            sub_hint = q.hint

        ctk.CTkLabel(
            prompt_card,
            text=prompt_title,
            font=(self._font, 22 if self._quiz_mode_code in ("dictation", "cloze") else 24, "bold"),
            text_color=theme.TEXT_PRIMARY,
            wraplength=640,
        ).pack(padx=20, pady=(20, 6))
        if sub_hint:
            ctk.CTkLabel(
                prompt_card,
                text=sub_hint,
                font=(self._mono if self._quiz_mode_code not in ("dictation", "cloze") else self._font, 13),
                text_color=theme.TEXT_MUTED,
                wraplength=620,
            ).pack(padx=20, pady=(0, 10))
        quiz_speak_row = ctk.CTkFrame(prompt_card, fg_color="transparent")
        quiz_speak_row.pack(pady=(4, 18))
        ctk.CTkButton(
            quiz_speak_row,
            text="🔊 Nghe UK",
            width=115,
            height=32,
            corner_radius=8,
            command=lambda e=q.entry: self._speak_entry(e, "uk"),
        ).pack(side="left", padx=5)
        ctk.CTkButton(
            quiz_speak_row,
            text="🔊 Nghe US",
            width=115,
            height=32,
            corner_radius=8,
            fg_color=theme.BG_CARD,
            text_color=theme.TEXT_PRIMARY,
            hover_color=theme.BG_HOVER,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
            command=lambda e=q.entry: self._speak_entry(e, "us"),
        ).pack(side="left", padx=5)

        if self._quiz_mode_code == "dictation":
            self.after(60, lambda e=q.entry: self._speak_entry(e, "us"))

        if self._quiz_mode_code in ("dictation", "cloze"):
            self._typing_var = ctk.StringVar()
            self._typing_entry = ctk.CTkEntry(
                wrap,
                textvariable=self._typing_var,
                placeholder_text="Gõ từ tiếng Anh rồi nhấn Enter...",
                height=44,
                font=(self._font, 16),
            )
            self._typing_entry.pack(fill="x", pady=(0, 10))
            self._typing_entry.focus_set()

            self._typing_feedback = ctk.CTkLabel(
                wrap,
                text="",
                font=(self._font, 14, "bold"),
                text_color=theme.TEXT_SECONDARY,
                wraplength=640,
                anchor="w",
            )
            self._typing_feedback.pack(fill="x", pady=(0, 10))

            btn_row = ctk.CTkFrame(wrap, fg_color="transparent")
            btn_row.pack(fill="x")
            self._typing_submit_btn = ctk.CTkButton(
                btn_row,
                text="Kiểm tra",
                width=120,
                height=38,
                corner_radius=10,
                font=(self._font, 14, "bold"),
                command=self._submit_typing_quiz,
            )
            self._typing_submit_btn.pack(side="left", padx=(0, 8))
            ctk.CTkButton(
                btn_row,
                text="💡 Gợi ý",
                width=95,
                height=38,
                corner_radius=10,
                fg_color=theme.BG_CARD_ALT,
                text_color=theme.TEXT_PRIMARY,
                hover_color=theme.BG_HOVER,
                border_width=1,
                border_color=theme.BORDER_SUBTLE,
                command=lambda w=q.entry.word: self._typing_feedback.configure(
                    text=f"Gợi ý: {build_word_hint(w)}", text_color=theme.AMBER
                ),
            ).pack(side="left")
            self._quiz_next_btn = ctk.CTkButton(
                btn_row,
                text="Câu tiếp theo →",
                height=38,
                corner_radius=10,
                font=(self._font, 14, "bold"),
                state="disabled",
                command=self._advance_quiz,
            )
            self._quiz_next_btn.pack(side="right")
            self._typing_entry.bind("<Return>", lambda _e: self._on_typing_enter())
        elif q.choices:
            # Multiple choice buttons
            self._mc_buttons: list[ctk.CTkButton] = []
            for idx, choice in enumerate(q.choices):
                btn = ctk.CTkButton(
                    wrap,
                    text=f"{idx + 1}.  {choice}",
                    anchor="w",
                    height=46,
                    corner_radius=10,
                    font=(self._font, 14),
                    fg_color=theme.BG_CARD_ALT,
                    text_color=theme.TEXT_PRIMARY,
                    hover_color=theme.BG_HOVER,
                    border_width=1,
                    border_color=theme.BORDER_SUBTLE,
                    command=lambda c=choice, i=idx: self._answer_mc(c, i),
                )
                btn.pack(fill="x", pady=5)
                self._mc_buttons.append(btn)

            self._quiz_next_btn = ctk.CTkButton(
                wrap,
                text="Câu tiếp theo →",
                height=38,
                corner_radius=10,
                font=(self._font, 14, "bold"),
                state="disabled",
                command=self._advance_quiz,
            )
            self._quiz_next_btn.pack(anchor="e", pady=(14, 0))
        else:
            # Flashcard mode
            if not self._quiz_revealed:
                ctk.CTkButton(
                    wrap,
                    text="Hiện đáp án",
                    height=42,
                    width=180,
                    corner_radius=10,
                    font=(self._font, 14, "bold"),
                    command=self._reveal_flashcard,
                ).pack(pady=14)
            else:
                ans_card = ctk.CTkFrame(
                    wrap,
                    fg_color=theme.SUCCESS_BG,
                    corner_radius=12,
                )
                ans_card.pack(fill="x", pady=(0, 16))
                ctk.CTkLabel(
                    ans_card,
                    text=q.answer,
                    font=(self._font, 18, "bold"),
                    text_color=theme.TEXT_PRIMARY,
                    wraplength=640,
                ).pack(padx=20, pady=18)

                grade_row = ctk.CTkFrame(wrap, fg_color="transparent")
                grade_row.pack()
                ctk.CTkButton(
                    grade_row,
                    text="✕ Chưa nhớ",
                    width=140,
                    height=40,
                    fg_color=theme.DANGER_BG,
                    text_color=theme.DANGER,
                    hover_color=theme.BORDER_SUBTLE,
                    font=(self._font, 14, "bold"),
                    command=lambda: self._grade_flashcard(False),
                ).pack(side="left", padx=8)
                ctk.CTkButton(
                    grade_row,
                    text="✓ Đã nhớ",
                    width=140,
                    height=40,
                    fg_color=theme.SUCCESS_BG,
                    text_color=theme.SUCCESS,
                    hover_color=theme.BORDER_SUBTLE,
                    font=(self._font, 14, "bold"),
                    command=lambda: self._grade_flashcard(True),
                ).pack(side="left", padx=8)

    def _on_typing_enter(self) -> None:
        if not self._quiz_answered:
            self._submit_typing_quiz()
        else:
            self._advance_quiz()

    def _submit_typing_quiz(self) -> None:
        if self._quiz_answered:
            return
        self._quiz_answered = True
        q = self._quiz_questions[self._quiz_idx]
        typed = self._typing_var.get().strip().casefold()
        expected = q.entry.word.strip().casefold()
        is_ok = typed == expected
        if is_ok:
            self._quiz_score += 1
            msg = f"✓ Chính xác! {q.entry.word} {q.entry.phonetics}"
            color = theme.SUCCESS
            self.learning.record_review(q.entry.word, 4, dataset=q.entry.dataset)
        else:
            self._quiz_missed.append(q)
            msg = f"✕ Chưa đúng. Đáp án: {q.entry.word} {q.entry.phonetics}"
            color = theme.DANGER
            self.learning.record_review(q.entry.word, 1, dataset=q.entry.dataset)

        if self._quiz_cloze_full:
            msg += f"\nVí dụ: {self._quiz_cloze_full}"
        self._typing_feedback.configure(text=msg, text_color=color)
        self._typing_entry.configure(state="disabled")
        self._typing_submit_btn.configure(state="disabled")
        self._quiz_next_btn.configure(state="normal")

    def _answer_mc(self, chosen: str, chosen_idx: int) -> None:
        if self._quiz_answered:
            return
        self._quiz_answered = True
        q = self._quiz_questions[self._quiz_idx]
        if chosen == q.answer:
            self._quiz_score += 1
            self.learning.record_review(q.entry.word, 4, dataset=q.entry.dataset)
        else:
            self._quiz_missed.append(q)
            self.learning.record_review(q.entry.word, 1, dataset=q.entry.dataset)

        for idx, btn in enumerate(self._mc_buttons):
            btn.configure(state="disabled")
            val = q.choices[idx]
            if val == q.answer:
                btn.configure(fg_color=theme.SUCCESS_BG, text_color=theme.SUCCESS, border_color=theme.SUCCESS)
            elif idx == chosen_idx:
                btn.configure(fg_color=theme.DANGER_BG, text_color=theme.DANGER, border_color=theme.DANGER)
        self._quiz_next_btn.configure(state="normal")

    def _reveal_flashcard(self) -> None:
        self._quiz_revealed = True
        self._render_quiz_question()

    def _grade_flashcard(self, known: bool) -> None:
        q = self._quiz_questions[self._quiz_idx]
        if known:
            self._quiz_score += 1
            self.learning.record_review(q.entry.word, 4, dataset=q.entry.dataset)
        else:
            self._quiz_missed.append(q)
            self.learning.record_review(q.entry.word, 1, dataset=q.entry.dataset)
        self._advance_quiz()

    def _advance_quiz(self) -> None:
        self._quiz_idx += 1
        self._quiz_answered = False
        self._quiz_revealed = False
        self._render_quiz_question()

    def _render_quiz_summary(self) -> None:
        total = len(self._quiz_questions)
        pct = round(self._quiz_score / total * 100, 1) if total else 0.0
        wrap = ctk.CTkFrame(self.quiz_stage, fg_color="transparent")
        wrap.grid(row=0, column=0, sticky="nsew", padx=28, pady=24)

        ctk.CTkLabel(
            wrap,
            text=f"Hoàn thành! Điểm của bạn: {self._quiz_score} / {total} ({pct}%)",
            font=(self._font, 22, "bold"),
            text_color=theme.TEXT_PRIMARY,
            anchor="w",
        ).pack(fill="x", pady=(0, 12))

        ctk.CTkButton(
            wrap,
            text="Làm lại bài mới",
            width=150,
            height=36,
            command=self._start_quiz,
        ).pack(anchor="w", pady=(0, 18))

        if self._quiz_missed:
            ctk.CTkLabel(
                wrap,
                text=f"Các từ cần ôn lại ({len(self._quiz_missed)}):",
                font=(self._font, 14, "bold"),
                text_color=theme.DANGER,
                anchor="w",
            ).pack(fill="x", pady=(0, 8))
            for q in self._quiz_missed:
                row = ctk.CTkFrame(
                    wrap,
                    fg_color=theme.BG_CARD_ALT,
                    corner_radius=10,
                    border_width=1,
                    border_color=theme.BORDER_SUBTLE,
                )
                row.pack(fill="x", pady=4)
                ctk.CTkLabel(
                    row,
                    text=f"{q.entry.word} {q.entry.phonetics} — {q.entry.meaning}",
                    font=(self._font, 13),
                    text_color=theme.TEXT_PRIMARY,
                    wraplength=600,
                    justify="left",
                    anchor="w",
                ).pack(side="left", padx=14, pady=10, fill="x", expand=True)
                ctk.CTkButton(
                    row,
                    text="🔊 US",
                    width=54,
                    height=30,
                    fg_color=theme.BG_CARD,
                    text_color=theme.TEXT_PRIMARY,
                    hover_color=theme.BG_HOVER,
                    border_width=1,
                    border_color=theme.BORDER_SUBTLE,
                    command=lambda e=q.entry: self._speak_entry(e, "us"),
                ).pack(side="right", padx=(4, 10), pady=8)
                ctk.CTkButton(
                    row,
                    text="🔊 UK",
                    width=54,
                    height=30,
                    command=lambda e=q.entry: self._speak_entry(e, "uk"),
                ).pack(side="right", padx=4, pady=8)

    def _render_stats_view(self) -> None:
        for child in self.stats_kpi_frame.winfo_children():
            child.destroy()
        for child in self.stats_scroll.winfo_children():
            child.destroy()

        stat_rows = self.index.stats()
        total_words = sum(int(r["total"]) for r in stat_rows)
        total_ipa = sum(int(r["with_phonetics"]) for r in stat_rows)
        learn_sum = self.learning.summary()
        kpis = [
            ("Tổng mục từ", f"{total_words:,}"),
            ("Chuỗi học SRS", f"{learn_sum['streak_days']} ngày"),
            ("Đã thuộc (SRS)", f"{learn_sum['mastered']} / {learn_sum['total_tracked']}"),
            ("Có phiên âm IPA", f"{total_ipa:,}"),
        ]
        for idx, (label, val) in enumerate(kpis):
            card = ctk.CTkFrame(
                self.stats_kpi_frame,
                fg_color=theme.BG_CARD,
                corner_radius=12,
                border_width=1,
                border_color=theme.BORDER_SUBTLE,
            )
            card.grid(row=0, column=idx, sticky="ew", padx=6 if idx in (1, 2) else (0, 6) if idx == 0 else (6, 0))
            ctk.CTkLabel(
                card,
                text=label,
                font=(self._font, 12),
                text_color=theme.TEXT_MUTED,
                anchor="w",
            ).pack(fill="x", padx=16, pady=(12, 2))
            ctk.CTkLabel(
                card,
                text=val,
                font=(self._font, 22, "bold"),
                text_color=theme.TEXT_PRIMARY,
                anchor="w",
            ).pack(fill="x", padx=16, pady=(0, 12))

        for row_idx, st in enumerate(stat_rows):
            ds = str(st["dataset"])
            card = ctk.CTkFrame(
                self.stats_scroll,
                fg_color=theme.BG_CARD_ALT,
                corner_radius=12,
                border_width=1,
                border_color=theme.BORDER_SUBTLE,
            )
            card.grid(row=row_idx, column=0, sticky="ew", padx=14, pady=6)
            card.grid_columnconfigure(0, weight=1)

            top = ctk.CTkFrame(card, fg_color="transparent")
            top.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 6))
            ctk.CTkLabel(
                top,
                text=DATASET_DISPLAY_NAMES.get(ds, ds),
                font=(self._font, 15, "bold"),
                text_color=theme.TEXT_PRIMARY,
            ).pack(side="left")
            ctk.CTkLabel(
                top,
                text=(
                    f"{st['total']:,} từ · IPA: {st['with_phonetics']:,} "
                    f"({st['phonetic_coverage_pct']}%) · Chủ đề/Loại: {st['categories']}"
                ),
                font=(self._font, 12),
                text_color=theme.TEXT_SECONDARY,
            ).pack(side="right")

            bar = ctk.CTkProgressBar(card, height=8)
            bar.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 12))
            bar.set(float(st["phonetic_coverage_pct"]) / 100.0)

    def destroy(self) -> None:
        self.speech.stop()
        self.index.close()
        super().destroy()


def launch_app(base_dir: str | Path = PROJECT_ROOT) -> None:
    """Launch the EnglishWords desktop dictionary app."""
    app = DictionaryApp(base_dir=base_dir)
    app.mainloop()
