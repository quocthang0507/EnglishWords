"""Daily Spaced Repetition (SM-2) learning tab for the DictionaryApp GUI."""

from __future__ import annotations

from typing import Callable

import customtkinter as ctk

from ..config import DATASET_DISPLAY_NAMES
from ..favorites import UserStateStore
from ..index import VocabIndex
from ..learning import LearningStore, SRSCard
from ..models import VocabEntry
from . import theme

LEARN_DATASET_OPTIONS: list[tuple[str, str]] = [
    ("Essential 3000", "essential3000"),
    ("IELTS", "ielts"),
    ("TOEFL", "toefl"),
    ("TOEIC", "toeic"),
    ("Động từ BQT", "irregverbs"),
    ("⭐ Yêu thích", "favorites"),
]


class LearningView(ctk.CTkFrame):
    """Interactive daily SM-2 Spaced Repetition study view."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        index: VocabIndex,
        learning_store: LearningStore,
        user_state: UserStateStore,
        speak_fn: Callable[[VocabEntry, str], None],
        font_family: str,
        mono_family: str,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.index = index
        self.learning = learning_store
        self.user_state = user_state
        self.speak_fn = speak_fn
        self._font = font_family
        self._mono = mono_family

        self._queue: list[tuple[VocabEntry, SRSCard]] = []
        self._total_in_session: int = 0
        self._session_reviewed: int = 0
        self._session_correct: int = 0
        self._revealed: bool = False

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        self._build_ui()
        self.refresh_dashboard()

    def _build_ui(self) -> None:
        # Row 0: KPI cards
        self.kpi_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.kpi_frame.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        for col in range(4):
            self.kpi_frame.grid_columnconfigure(col, weight=1)

        # Row 1: Controls bar
        ctrl = ctk.CTkFrame(
            self,
            fg_color=theme.BG_CARD,
            corner_radius=14,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        ctrl.grid(row=1, column=0, sticky="ew", pady=(0, 14))

        ctk.CTkLabel(
            ctrl,
            text="Mục tiêu/ngày:",
            font=(self._font, 12, "bold"),
            text_color=theme.TEXT_MUTED,
        ).pack(side="left", padx=(14, 4), pady=12)

        self.goal_var = ctk.StringVar(value=f"{self.learning.daily_goal} từ")
        ctk.CTkOptionMenu(
            ctrl,
            values=["10 từ", "20 từ", "30 từ", "50 từ"],
            variable=self.goal_var,
            width=88,
            height=32,
            font=(self._font, 12),
            command=self._on_goal_change,
        ).pack(side="left", padx=(0, 10), pady=12)

        self.ds_var = ctk.StringVar(value="Essential 3000")
        ctk.CTkOptionMenu(
            ctrl,
            values=[lbl for lbl, _ in LEARN_DATASET_OPTIONS],
            variable=self.ds_var,
            width=145,
            height=32,
            font=(self._font, 12),
        ).pack(side="left", padx=4, pady=12)

        self.batch_var = ctk.StringVar(value="10 từ")
        ctk.CTkOptionMenu(
            ctrl,
            values=["10 từ", "20 từ"],
            variable=self.batch_var,
            width=82,
            height=32,
            font=(self._font, 12),
        ).pack(side="left", padx=4, pady=12)

        self.auto_speak_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(
            ctrl,
            text="Tự phát âm",
            variable=self.auto_speak_var,
            font=(self._font, 12),
        ).pack(side="left", padx=8, pady=12)

        ctk.CTkButton(
            ctrl,
            text="✨ Học từ mới",
            width=118,
            height=34,
            corner_radius=8,
            fg_color=theme.BG_CARD_ALT,
            text_color=theme.TEXT_PRIMARY,
            hover_color=theme.BG_HOVER,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
            font=(self._font, 13, "bold"),
            command=self.start_new_words_session,
        ).pack(side="right", padx=(6, 14), pady=12)

        ctk.CTkButton(
            ctrl,
            text="📬 Ôn tập hôm nay",
            width=145,
            height=34,
            corner_radius=8,
            font=(self._font, 13, "bold"),
            command=self.start_due_session,
        ).pack(side="right", padx=4, pady=12)

        # Row 2: Study stage
        self.stage = ctk.CTkScrollableFrame(
            self,
            fg_color=theme.BG_CARD,
            corner_radius=14,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        self.stage.grid(row=2, column=0, sticky="nsew")
        self.stage.grid_columnconfigure(0, weight=1)

    def _on_goal_change(self, val: str) -> None:
        num = int(val.split()[0])
        self.learning.set_daily_goal(num)
        self.refresh_dashboard()

    def refresh_dashboard(self) -> None:
        for child in self.kpi_frame.winfo_children():
            child.destroy()

        s = self.learning.summary()
        kpis = [
            ("🔥 Chuỗi học", f"{s['streak_days']} ngày", f"Kỷ lục: {s['longest_streak']} ngày"),
            (
                "🎯 Mục tiêu hôm nay",
                f"{s['reviewed_today']} / {s['daily_goal']}",
                f"Độ chính xác: {s['accuracy_pct']}%",
            ),
            (
                "📬 Cần ôn hôm nay",
                f"{s['due_today']}",
                f"Đang theo dõi: {s['total_tracked']} từ",
            ),
            (
                "🏆 Đã thuộc",
                f"{s['mastered']}",
                f"Ôn tập: {s['review']} · Đang học: {s['learning']}",
            ),
        ]
        for idx, (title, val, sub) in enumerate(kpis):
            card = ctk.CTkFrame(
                self.kpi_frame,
                fg_color=theme.BG_CARD,
                corner_radius=12,
                border_width=1,
                border_color=theme.BORDER_SUBTLE,
            )
            pad_x = 6 if idx in (1, 2) else (0, 6) if idx == 0 else (6, 0)
            card.grid(row=0, column=idx, sticky="ew", padx=pad_x)
            ctk.CTkLabel(
                card,
                text=title,
                font=(self._font, 12),
                text_color=theme.TEXT_MUTED,
                anchor="w",
            ).pack(fill="x", padx=14, pady=(10, 2))
            ctk.CTkLabel(
                card,
                text=val,
                font=(self._font, 22, "bold"),
                text_color=theme.TEXT_PRIMARY,
                anchor="w",
            ).pack(fill="x", padx=14)
            ctk.CTkLabel(
                card,
                text=sub,
                font=(self._font, 11),
                text_color=theme.TEXT_SECONDARY,
                anchor="w",
            ).pack(fill="x", padx=14, pady=(2, 10))

        if not self._queue:
            self._render_idle()

    def _render_idle(self) -> None:
        for child in self.stage.winfo_children():
            child.destroy()

        due_count = len(self.learning.get_due_cards())
        wrap = ctk.CTkFrame(self.stage, fg_color="transparent")
        wrap.grid(row=0, column=0, padx=32, pady=42)

        title = (
            f"Bạn có {due_count} từ đến hạn ôn tập hôm nay!"
            if due_count > 0
            else "Hôm nay bạn đã hoàn thành hết thẻ đến hạn!"
        )
        ctk.CTkLabel(
            wrap,
            text=title,
            font=(self._font, 20, "bold"),
            text_color=theme.TEXT_PRIMARY,
        ).pack(pady=(0, 8))
        ctk.CTkLabel(
            wrap,
            text=(
                "Hệ thống lặp lại ngắt quãng (SM-2) tự động lên lịch ôn lại đúng lúc bạn sắp quên.\n"
                "Nhấn 'Ôn tập hôm nay' để ôn thẻ đến hạn hoặc 'Học từ mới' để thêm từ vào lộ trình."
            ),
            font=(self._font, 13),
            text_color=theme.TEXT_SECONDARY,
            justify="center",
        ).pack(pady=(0, 18))

    def _selected_dataset_code(self) -> str:
        lbl = self.ds_var.get()
        for disp, code in LEARN_DATASET_OPTIONS:
            if disp == lbl:
                return code
        return "essential3000"

    def start_due_session(self) -> None:
        due_cards = self.learning.get_due_cards()
        if not due_cards:
            self.start_new_words_session()
            return
        words = [c.word for c in due_cards]
        by_word = self.index.get_by_words(words)
        queue: list[tuple[VocabEntry, SRSCard]] = []
        for card in due_cards:
            entry = by_word.get(card.word.casefold())
            if entry is None:
                entry = VocabEntry(word=card.word, meaning="(Không có trong kho dữ liệu)", dataset=card.dataset)
            queue.append((entry, card))
        self._begin_queue(queue)

    def start_new_words_session(self) -> None:
        batch_size = int(self.batch_var.get().split()[0])
        ds_code = self._selected_dataset_code()
        if ds_code == "favorites":
            candidates = list(self.index.get_by_words(self.user_state.favorites).values())
        else:
            candidates = self.index.sample_entries(dataset=ds_code, limit=max(100, batch_size * 5))

        new_entries = [e for e in candidates if not self.learning.is_enrolled(e.word)][:batch_size]
        if not new_entries:
            for child in self.stage.winfo_children():
                child.destroy()
            ctk.CTkLabel(
                self.stage,
                text="Không tìm thấy thêm từ mới chưa học trong bộ đã chọn.",
                font=(self._font, 14),
                text_color=theme.TEXT_MUTED,
            ).pack(pady=50)
            return

        queue: list[tuple[VocabEntry, SRSCard]] = []
        for entry in new_entries:
            card = self.learning.enroll(entry.word, dataset=entry.dataset)
            queue.append((entry, card))
        self.refresh_dashboard()
        self._begin_queue(queue)

    def _begin_queue(self, queue: list[tuple[VocabEntry, SRSCard]]) -> None:
        self._queue = queue
        self._total_in_session = len(queue)
        self._session_reviewed = 0
        self._session_correct = 0
        self._revealed = False
        self._render_current_card()

    def _render_current_card(self) -> None:
        for child in self.stage.winfo_children():
            child.destroy()

        if not self._queue:
            self._render_session_complete()
            return

        entry, card = self._queue[0]
        done_cnt = self._total_in_session - len(self._queue)
        wrap = ctk.CTkFrame(self.stage, fg_color="transparent")
        wrap.grid(row=0, column=0, sticky="nsew", padx=28, pady=22)
        wrap.grid_columnconfigure(0, weight=1)

        top = ctk.CTkFrame(wrap, fg_color="transparent")
        top.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(
            top,
            text=f"Thẻ {done_cnt + 1} / {self._total_in_session} · Trạng thái: {card.mastery.upper()}",
            font=(self._font, 12, "bold"),
            text_color=theme.TEXT_SECONDARY,
        ).pack(side="left")
        ctk.CTkLabel(
            top,
            text=DATASET_DISPLAY_NAMES.get(entry.dataset, entry.dataset),
            font=(self._font, 12, "bold"),
            text_color=theme.ACCENT,
        ).pack(side="right")

        bar = ctk.CTkProgressBar(wrap, height=8)
        bar.pack(fill="x", pady=(0, 18))
        bar.set((done_cnt + 1) / max(1, self._total_in_session))

        card_box = ctk.CTkFrame(
            wrap,
            fg_color=theme.BG_CARD_ALT,
            corner_radius=14,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        card_box.pack(fill="x", pady=(0, 16))

        ctk.CTkLabel(
            card_box,
            text=entry.word,
            font=(self._font, 30, "bold"),
            text_color=theme.TEXT_PRIMARY,
        ).pack(padx=20, pady=(22, 4))

        meta_parts = [p for p in (entry.phonetics, entry.pos, entry.cefr) if p]
        if meta_parts:
            ctk.CTkLabel(
                card_box,
                text=" · ".join(meta_parts),
                font=(self._mono, 13),
                text_color=theme.TEXT_MUTED,
            ).pack(padx=20, pady=(0, 10))

        speak_row = ctk.CTkFrame(card_box, fg_color="transparent")
        speak_row.pack(pady=(0, 18))
        ctk.CTkButton(
            speak_row,
            text="🔊 UK",
            width=84,
            height=32,
            command=lambda e=entry: self.speak_fn(e, "uk"),
        ).pack(side="left", padx=5)
        ctk.CTkButton(
            speak_row,
            text="🔊 US",
            width=84,
            height=32,
            fg_color=theme.BG_CARD,
            text_color=theme.TEXT_PRIMARY,
            hover_color=theme.BG_HOVER,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
            command=lambda e=entry: self.speak_fn(e, "us"),
        ).pack(side="left", padx=5)

        if not self._revealed:
            if self.auto_speak_var.get():
                self.after(60, lambda e=entry: self.speak_fn(e, "us"))
            ctk.CTkButton(
                wrap,
                text="Hiện đáp án",
                width=200,
                height=44,
                corner_radius=10,
                font=(self._font, 15, "bold"),
                command=self._reveal,
            ).pack(pady=10)
            return

        # Revealed answer + Oxford senses + personal note
        ans_box = ctk.CTkFrame(
            wrap,
            fg_color=theme.BG_CARD_ALT,
            corner_radius=12,
            border_width=1,
            border_color=theme.BORDER_SUBTLE,
        )
        ans_box.pack(fill="x", pady=(0, 16))
        ctk.CTkLabel(
            ans_box,
            text=entry.meaning,
            font=(self._font, 18, "bold"),
            text_color=theme.TEXT_PRIMARY,
            wraplength=640,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=18, pady=(14, 8))

        if entry.senses:
            for sense in entry.senses[:2]:
                if not isinstance(sense, dict):
                    continue
                defn = str(sense.get("definition") or "").strip()
                exs = sense.get("examples") or []
                if defn:
                    ctk.CTkLabel(
                        ans_box,
                        text=f"• {defn}",
                        font=(self._font, 13),
                        text_color=theme.TEXT_SECONDARY,
                        wraplength=620,
                        justify="left",
                        anchor="w",
                    ).pack(fill="x", padx=18, pady=2)
                if isinstance(exs, list) and exs:
                    ctk.CTkLabel(
                        ans_box,
                        text=f"   “{exs[0]}”",
                        font=(self._font, 12, "italic"),
                        text_color=theme.TEXT_MUTED,
                        wraplength=600,
                        justify="left",
                        anchor="w",
                    ).pack(fill="x", padx=18, pady=(0, 4))

        note = self.learning.get_note(entry.word)
        if note:
            ctk.CTkLabel(
                ans_box,
                text=f"📝 Ghi chú: {note}",
                font=(self._font, 12),
                text_color=theme.AMBER,
                wraplength=620,
                justify="left",
                anchor="w",
            ).pack(fill="x", padx=18, pady=(4, 10))
        else:
            ctk.CTkFrame(ans_box, height=8, fg_color="transparent").pack(fill="x")

        # 4 SM-2 rating buttons
        rate_row = ctk.CTkFrame(wrap, fg_color="transparent")
        rate_row.pack(fill="x")
        for col in range(4):
            rate_row.grid_columnconfigure(col, weight=1)

        ratings = [
            (1, "Quên", theme.DANGER_BG, theme.DANGER),
            (3, "Khó", theme.AMBER_BG, theme.AMBER),
            (4, "Tốt", theme.BG_SELECTED, theme.ACCENT),
            (5, "Dễ", theme.SUCCESS_BG, theme.SUCCESS),
        ]
        for idx, (q_val, label, bg_c, fg_c) in enumerate(ratings):
            days = card.preview_next_interval(q_val)
            ctk.CTkButton(
                rate_row,
                text=f"{label}\n({days} ngày)",
                height=52,
                corner_radius=10,
                fg_color=bg_c,
                text_color=fg_c,
                hover_color=theme.BG_HOVER,
                border_width=1,
                border_color=fg_c,
                font=(self._font, 13, "bold"),
                command=lambda q=q_val: self._rate_current(q),
            ).grid(row=0, column=idx, sticky="ew", padx=5)

    def _reveal(self) -> None:
        self._revealed = True
        self._render_current_card()

    def _rate_current(self, quality: int) -> None:
        if not self._queue:
            return
        entry, _card = self._queue.pop(0)
        self.learning.record_review(entry.word, quality, dataset=entry.dataset)
        self._session_reviewed += 1
        if quality >= 3:
            self._session_correct += 1
        self._revealed = False
        self.refresh_dashboard()
        if self._queue:
            self._render_current_card()
        else:
            self._render_session_complete()

    def _render_session_complete(self) -> None:
        for child in self.stage.winfo_children():
            child.destroy()

        pct = (
            round(self._session_correct / self._session_reviewed * 100.0, 1)
            if self._session_reviewed
            else 0.0
        )
        s = self.learning.summary()
        wrap = ctk.CTkFrame(self.stage, fg_color="transparent")
        wrap.grid(row=0, column=0, padx=32, pady=42)

        ctk.CTkLabel(
            wrap,
            text=f"🎉 Hoàn thành phiên học! ({self._session_reviewed} thẻ · {pct}% nhớ)",
            font=(self._font, 20, "bold"),
            text_color=theme.SUCCESS,
        ).pack(pady=(0, 8))
        ctk.CTkLabel(
            wrap,
            text=f"Chuỗi học hiện tại: {s['streak_days']} ngày · Hôm nay: {s['reviewed_today']}/{s['daily_goal']} từ",
            font=(self._font, 14),
            text_color=theme.TEXT_SECONDARY,
        ).pack(pady=(0, 18))
        ctk.CTkButton(
            wrap,
            text="✨ Học tiếp lô từ mới",
            height=38,
            width=180,
            corner_radius=10,
            font=(self._font, 14, "bold"),
            command=self.start_new_words_session,
        ).pack()
