# EnglishWords

Kho dữ liệu từ vựng tiếng Anh – tiếng Việt kèm công cụ tra cứu, kiểm tra dữ liệu, lấy phiên âm IPA, xuất dữ liệu (JSON/CSV/TSV/Anki) và luyện tập qua terminal. Không cần cài đặt thư viện bên thứ ba (chỉ dùng Python 3 standard library).

## Bộ dữ liệu

- `essential3000.txt` / `new_essential3000.txt`: 3000 từ vựng cơ bản (có phiên âm UK/US trong bản `new_*`).
- `ielts.txt` / `new_ielts.txt`: Từ vựng IELTS.
- `toefl.txt` / `new_toefl.txt`: Từ vựng TOEFL.
- `toeic.txt` / `new_toeic.txt`: Từ vựng TOEIC phân nhóm theo chủ đề.
- `irregverbs.txt`: Bảng động từ bất quy tắc (`V1 \t V2 \t V3 ; nghĩa`).
- `en-vi.txt`, `vi-en.txt`: Từ điển song ngữ Anh–Việt / Việt–Anh phân cách bằng tab.
- `wordsEnNew.txt`: Danh sách từ tiếng Anh (~85.000 từ).

## Công cụ `vocab_tool.py`

```bash
# Tra cứu từ hoặc nghĩa tiếng Việt
python3 vocab_tool.py search "accommodate"
python3 vocab_tool.py search "hợp đồng" --dataset toeic

# Thống kê số lượng từ và tỉ lệ có phiên âm
python3 vocab_tool.py stats
python3 vocab_tool.py stats --json

# Kiểm tra lỗi định dạng trong toàn bộ file dữ liệu
python3 vocab_tool.py validate

# Xuất dữ liệu sang JSON, CSV, TSV hoặc Anki (có tùy chọn gộp trùng lặp)
python3 vocab_tool.py export --dataset toefl --format json -o toefl.json
python3 vocab_tool.py export --dataset all --dedupe --format anki -o anki_deck.txt

# Luyện từ vựng trên terminal (mc: trắc nghiệm, flashcard: thẻ nhớ, typing: gõ đáp án)
python3 vocab_tool.py quiz --dataset ielts -n 10 --mode mc

# Điền bổ sung phiên âm offline từ các file new_*.txt có sẵn
python3 vocab_tool.py backfill-phonetics toeic.txt -o new_toeic.txt --dry-run
```

## Công cụ `GetPhonetics.py`

Lấy phiên âm IPA (Anh–Anh / Anh–Mỹ) từ Oxford Learner's Dictionaries (kết hợp cache từ các file `new_*.txt` sẵn có):

```bash
# Tra phiên âm một từ
python3 GetPhonetics.py --word accommodate

# Bổ sung phiên âm cho file từ vựng (hỗ trợ --resume khi chạy lại)
python3 GetPhonetics.py toeic.txt -o new_toeic.txt --resume --delay 0.2
```

## Chạy kiểm thử (Unit Tests)

```bash
python3 -m unittest discover -s tests -v
```
