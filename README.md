# EnglishWords

Ứng dụng từ điển Anh–Việt offline có phát âm (GUI desktop hiện đại với `CustomTkinter`), kèm bộ công cụ dòng lệnh (CLI) để tra cứu, kiểm tra dữ liệu, lấy phiên âm IPA, xuất Anki/JSON/CSV/TSV và luyện tập từ vựng.

## Cấu trúc dự án

```text
EnglishWords/
├── data/
│   ├── raw/                  # Danh sách từ vựng gốc (essential3000, ielts, toefl, toeic)
│   ├── phonetics/            # Bản đã bổ sung phiên âm IPA UK/US (new_*.txt)
│   ├── irregverbs.txt        # Động từ bất quy tắc (V1 / V2 / V3)
│   ├── en-vi.txt             # Từ điển song ngữ Anh–Việt
│   ├── vi-en.txt             # Từ điển song ngữ Việt–Anh
│   └── wordsEnNew.txt        # Danh sách ~85.000 từ tiếng Anh
├── src/english_words/
│   ├── config.py             # Đường dẫn và phân giải dữ liệu
│   ├── models.py             # Dataclass VocabEntry, ValidationReport, QuizQuestion
│   ├── repository.py         # Đọc/tìm kiếm/thống kê/kiểm tra/xuất dữ liệu
│   ├── phonetics.py          # Lấy phiên âm IPA từ Oxford Learner's Dictionaries
│   ├── quiz.py               # Sinh câu hỏi và luyện tập từ vựng
│   ├── speech.py             # Phát âm offline (macOS `say`, Linux `espeak`, fallback `pyttsx3`)
│   ├── favorites.py          # Lưu từ yêu thích, lịch sử tra cứu, theme & tốc độ đọc
│   ├── cli.py                # Giao diện CLI thống nhất
│   └── gui/                  # Ứng dụng Desktop GUI (CustomTkinter)
├── scripts/
│   ├── run_gui.py            # Khởi chạy ứng dụng GUI
│   └── run_cli.py            # Khởi chạy công cụ CLI
├── tests/                    # Unit tests & GUI smoke tests
├── GetPhonetics.py           # Shim tương thích ngược cho phonetics CLI/module
├── vocab_tool.py             # Shim tương thích ngược cho CLI chính
└── requirements.txt
```

## Cài đặt môi trường ảo (`venv`)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

## Chạy ứng dụng từ điển GUI

```bash
.venv/bin/python scripts/run_gui.py
# hoặc:
.venv/bin/python vocab_tool.py gui
```

**Tính năng nổi bật của GUI:**
- **Tra từ tức thì**: Tìm kiếm trực tiếp theo từ tiếng Anh hoặc nghĩa tiếng Việt (có lọc theo bộ từ và khớp chính xác), gợi ý từ mỗi ngày, lịch sử tra cứu và đối chiếu nghĩa ở các bộ từ khác.
- **Phát âm chuẩn UK / US (Oxford + Offline TTS)**: Ưu tiên phát âm thu âm chuẩn UK/US từ Oxford Learner's Dictionaries (tự động lưu cache vào `~/.english_words_audio_cache` để nghe lại offline), tự động chuyển sang giọng hệ thống (`Daniel` UK, `Samantha` US, `Linh` Việt trên macOS hoặc `espeak`/`pyttsx3`) khi ngoại tuyến hoặc với cụm từ dài. Có nút bật/tắt **Giọng chuẩn Oxford** và chỉnh tốc độ đọc (`0.75x`, `1.0x`, `1.25x`).
- **Yêu thích & Luyện tập**: Lưu từ vựng yêu thích, ôn tập theo chế độ **Trắc nghiệm** hoặc **Flashcard** (hỗ trợ cả 2 chiều Anh → Việt / Việt → Anh).
- **Giao diện Dark / Light / System**: Phím tắt `⌘K`/`Ctrl+K` (tìm nhanh), `↑`/`↓` (chọn từ), `Enter` (phát âm), `⌘S`/`Ctrl+S` (lưu từ).

## Công cụ dòng lệnh (CLI)

```bash
# Tra cứu từ hoặc nghĩa tiếng Việt
.venv/bin/python vocab_tool.py search "accommodate"

# Thống kê bộ dữ liệu
.venv/bin/python vocab_tool.py stats

# Kiểm tra lỗi định dạng toàn bộ dữ liệu
.venv/bin/python vocab_tool.py validate

# Xuất dữ liệu sang JSON, CSV, TSV hoặc Anki
.venv/bin/python vocab_tool.py export --dataset all --dedupe --format anki -o anki_deck.txt

# Luyện từ vựng trên terminal
.venv/bin/python vocab_tool.py quiz --dataset ielts -n 10 --mode mc

# Lấy phiên âm IPA
.venv/bin/python GetPhonetics.py --word accommodate
```

## Chạy kiểm thử

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m unittest discover -s tests -v
```
