# IELTS Hub — Kế hoạch & Theo dõi tiến độ

> **Mục tiêu:** **Overall 6.5** (điểm tháng 5: `R 7.0 | L 6.0 | W 6.0 | S 5.5` → mục tiêu giữ `R 7.0`, `W 6.0`; nâng **`L 6.0 → 6.5+`** và **`S 5.5 → 6.0+`**).
> **Chiến lược Speaking:** *Simple & Fluent* — dùng thì cơ bản, chia đúng thì, từ vựng B1–B2 thông dụng, nói trôi chảy không ngập ngừng.
> **Kho đề:** Cambridge IELTS **7–19** (tự convert local 100%, **0 đồng API quota**).

---

## Tổng quan tiến độ

| Chặng | Nội dung | Trạng thái | Ghi chú |
|---|---|---|---|
| **Chặng 1** | Fork repo, Migration Streak, GPU convert Cam 15–19, Listening Dictation Studio | `[x]` Hoàn tất | `8eff415` · 77 tracks / 266 MB · 54/54 tests pass |
| **Dữ liệu Cam 7–14** | Convert audio Cam 7–14 (128 tracks) bằng GPU local `faster-whisper` | `[x]` Hoàn tất | **0 quota API** · Đủ **Cam 7–19**: **`208/208`** tracks / `12,543` câu (`cam17_t4_p2..4` AI voice) |
| **Chặng 2** | AI Speaking Coach (Mode A: Push-to-Talk, Simple & Fluent 6.0–6.5) | `[x]` Hoàn tất | Gemini Free Tier + Groq Free Tier + `edge-tts` + Offline Mode · 61/61 tests pass |
| **Chặng 3** | Writing ↔ Speaking Bridge (`/practice`) + Local OCR Cam PDF + Reading Tracker | `[x]` Hoàn tất | 5-tab Studio · Cam 18–19 OCR (8 T1 + charts, 8 T2, 8 Sp) · 65/65 tests pass |
| **Chặng 3.5** | Reading Studio chuyên biệt (`/reading`) + Writing Studio chuyên biệt (`/writing`) | `[x]` Hoàn tất | Đủ **Cam 7–19** (`52` đề / `156` passages, `40/40` đáp án kèm nhãn `AI`) |
| **Chặng 3.8** | **CD-IELTS Mock Exam Center (`/exam`)** — Đủ 4 kỹ năng thi thử Strict | `[x]` Hoàn tất | Migration #6 (`mock_attempts`) · 20 Listening mocks (`40/40`) + R/W/S |
| **Chặng 3.9** | **Giao diện CD-IELTS máy tính (`/listening`, `/reading`, `/writing`)** + Dropdown lưu lựa chọn | `[x]` Hoàn tất | `cd-ielts.{css,js}`, chia đôi kéo thả 50/50, bottom Q-nav, lưu `localStorage` |
| **Chặng 4** | AI Speaking Mode B (Realtime Voice) + Go-Live thay `english-hub` | `[~]` Đã Go-Live trên Pi | Live tại `https://pi-server.tailc7bedc.ts.net` (còn Mode B Realtime Voice) |

---

## Chặng 1 — Nền móng & Listening Dictation Studio (Cam 15–19) `[x]`

- [x] Fork độc lập sang `/home/huy/Code/04_Personal/ielts-hub` (giữ nguyên `english-shadowing-app`).
- [x] Thiết kế Migration #4 (`dictation_progress`, `dictation_sessions`, `speaking_sessions`, `reading_logs`).
- [x] Bảo toàn streak 100%: gộp `sessions` cũ + `dictation_sessions` → `listening`; `speaking` dùng `speaking_since` (giống `vocab_since`).
- [x] Thêm CLI `python -m hub import-from-hub` copy user, password hash, streak, Anki, Telegram, Push, keys.
- [x] Pipeline GPU `tools/cam_importer/convert.py` (`medium.en`, `int8_float16`, `BatchedInferencePipeline`, `unrar-cffi`, xuất MP3 mono 64kbps).
- [x] Convert xong **Cam 15–19**: `77/80` tracks (Cam 17 T4 P2–4 thiếu trong file zip gốc, đã gắn cờ `missing`), `4,493` câu luyện tập, `266 MB`, `0` hallucination.
- [x] Xây `/listening` với 4 bước luyện tập (**`1 · Part Test (10Q)`** → `2 · Full Dictation`, `3 · Cloze`, `4 · Shadow/Read aloud`), tự gắn badge `10Q` cho 68 part Cam 15–19, nhắc câu làm sai khi chuyển sang chép chính tả, tag lỗi nghe, tra từ + lưu Anki 1 chạm.
- [x] Tests: `54/54` passed + Flask smoke check pass.

---

## Mở rộng dữ liệu — Cam 7–14 (Audio GPU + OCR PDF scan)

- **Kiểm tra chi phí quota:** **0 đồng / 0 quota API** cho cả phần Audio lẫn phần OCR PDF scan (chạy 100% local trên máy cá nhân).
- [x] Khảo sát `BỘ ĐỀ CAMBRIDGE IELTS 7_14.zip` (`Cambridge IELTS 14.rar` + `CAMBRIDGE IELTS 7-13.rar` lồng 2–3 lớp).
- [x] Mở rộng `tools/cam_importer/convert.py` hỗ trợ đủ parser Cam 7–14 (đặc biệt: Cam 7/8/13 quy đổi `CD+Track`, Cam 12 `Test 5–8 → Test 1–4`, Cam 13 lọc `__MACOSX`, Cam 11 loại trùng).
- [x] Verify `--dry-run` đủ `128/128` tracks (`16` tracks × 8 cuốn Cam 7–14).
- [x] Hoàn tất conversion **Cam 7–14** (`128/128` tracks, `1h09m32s`, `0` lỗi) → tổng toàn bộ **Cam 7–19** trong `data/ielts-pack/`: **`205` tracks / `12,513` câu luyện tập / `712 MB`**, `0` hallucination, `0` timestamp lỗi (chỉ thiếu `cam17_t4_p2..4` trong zip gốc).
  - *(Lưu ý nhỏ: `cam14_t2_p4` dài `1041s` / 151 câu — file MP3 gốc dài hơn bình thường, dictation vẫn chạy bình thường.)*
- [x] *(Chặng 3)* Xây script local OCR (`tools/cam_importer/extract_pdfs.py`, CPU `pymupdf` + `rapidocr-onnxruntime`, **0 quota**) và trích xong **Cam 18–19** (`8` Task 1 + 8 ảnh biểu đồ PNG, `8` Task 2, `8` Speaking cues). Có thể chạy mở rộng `--books 15 16 17` bất kỳ lúc nào.

---

## Chặng 2 — AI Speaking Coach (Mode A: Push-to-Talk) `[x]`

Mục tiêu: luyện nói theo chiến lược **Simple & Fluent Band 6.0–6.5**, không nhồi từ khó C1–C2, chi phí **0 đồng** (Gemini Free Tier + Groq Free Tier + `edge-tts` + Ollama tùy chọn + chế độ tự luyện offline không cần API key).

- [x] Migration #5: bảng `mistake_log` (gom lỗi thì/ngữ pháp từ cả Speaking & Writing, đếm số lần lặp lại).
- [x] Config & deps: thêm `edge-tts>=7.0`, nâng `MAX_CONTENT_LENGTH = 12 MB`, biến môi trường `GEMINI_API_KEY`, `GROQ_API_KEY`, `OLLAMA_URL`.
- [x] `hub/speaking_bank.py`: ngân hàng đề curated (8 chủ đề Warm-up, 6 bộ Tense Reflex Drill, 12 bộ Part 1–2–3 Mock).
- [x] `hub/tts_service.py`: giọng Anh-Anh (`en-GB-SoniaNeural`) qua `edge-tts` có cache MP3 trên đĩa (fallback `speechSynthesis`).
- [x] `hub/ai_provider.py`: đo WPM/ngập ngừng/pause thuần Python + Groq Whisper STT + Gemini Flash multimodal + fallback tự động Groq LLM / Ollama + prompt ép luật *Simple & Fluent 6.5*.
- [x] `hub/speaking_service.py` + `hub/routes/speaking.py` (`/api/speaking/*`).
- [x] Giao diện `/speaking` (`web/speaking.html`, `speaking-studio.css`, `speaking-studio.js`): 3 chế độ, timer Part 2 (1p chuẩn bị + 2p nói), nút *Re-speak* bản sửa, *Save to Anki*, lịch sử buổi nói & Sổ lỗi thì.
- [x] Cập nhật `/today` thành **4 habit cards** (Vocab, Writing/Practice, Listening, Speaking) + hàng Speaking trên heatmap 14 ngày.
- [x] Bộ test `test_speaking.py` & `test_cam_importer.py` + smoke check (`61/61` passed).

---

## Chặng 3 — Writing ↔ Speaking Bridge + Local OCR + Reading Tracker `[x]`

- [x] Nâng cấp `/practice` (giữ nguyên Daily Practice Tick + Rich-Text Editor + History) thành Studio 5 tab:
  - **Write-to-Speak:** viết câu trả lời nháp → AI sửa đúng thì & đơn giản hóa → rút 3–4 bullet → nút **"Speak this now →"** nhảy thẳng sang `/speaking` kèm bullets.
  - **Writing Task 1 & 2 (Cam + Sample):** đếm chữ (`150+`/`250+`), timer (`20m`/`40m`), hiện ảnh biểu đồ Task 1 PNG, chấm theo rubric giữ vững 6.0–6.5 & cảnh báo rủi ro tụt `<6.0`.
  - **Today's Anki Words:** `AnkiService.today_words()` tự kéo từ vựng vừa ôn trong Anki để đặt câu & kiểm tra.
  - **Reading 7.0 Tracker:** API + UI dùng bảng `reading_logs`, tự quy đổi Band IELTS Academic Reading (hỗ trợ cả Full Test 40 câu & từng Passage 13–14 câu), thống kê dạng bài hay sai.
  - **Unified Mistake Log:** lọc chung `All | Speaking | Writing` từ bảng `mistake_log`.
- [x] Script local OCR `tools/cam_importer/extract_pdfs.py` (CPU, **0 quota**) trích xong **Cam 18** (native text) & **Cam 19** (RapidOCR scanned PDF): `8` Task 1 + 8 ảnh biểu đồ PNG + `8` Task 2 + `8` Speaking cues.
- [x] Tests: `test_practice_studio.py` + smoke check (`65/65` passed).

---

## Chặng 3.5 — Reading Studio (`/reading`) & Writing Studio (`/writing`) `[x]`

- [x] `tools/cam_importer/extract_reading.py` + `extract_reading_keys.py` (CPU, **0 quota**) đã trích **đầy đủ 52 đề Reading Cam 7–19** (`156` passages, `40/40` đáp án auto-grade cho cả `52/52` đề):
  - **Cam 18** (`4/4` tests): hỗ trợ cả **Text Mode** (tra từ + lưu Anki + tô highlight vàng) lẫn **PDF Pages**.
  - **Cam 7–17 & Cam 19** (`48/48` tests): **PDF Pages** sắc nét (zoom `85% / 100% / 125%`) + ảnh Key gốc (`Cam 7–14, 16–19`, chuẩn hóa Cam 12 `Test 5–8 → 1–4`, xử lý trang lặp Cam 11 & watermark Cam 13 T4) + `Cam 15` giải bằng Gemini Vision từ trang đề gốc (toàn bộ `40/40` gắn nhãn **`AI`**).
  - Các câu OCR sót trên `Cam 7–14, 16–19` được bổ sung từ ảnh Key gốc bằng Gemini Vision và gắn **`aiKeys`** (hiển thị badge **`AI`** trên UI).
- [x] Backend [reading_pack.py](file:///home/huy/Code/04_Personal/ielts-hub/hub/reading_pack.py) + [reading.py](file:///home/huy/Code/04_Personal/ielts-hub/hub/routes/reading.py): ẩn đáp án trước khi chấm, chấm thông minh (`flavour / flavor`, `(food) consumption`, `string(s)`, `t`/`f`/`ng`), tự lưu vào `reading_logs`.
- [x] Giao diện `/reading` ([reading.html](file:///home/huy/Code/04_Personal/ielts-hub/web/reading.html), `reading-studio.{css,js}`): chia đôi màn hình kiểu thi máy IELTS, timer `20m/60m`, bảng trả lời Q1–40 kèm chip `TRUE/FALSE/NOT GIVEN/YES/NO`, và Reading 7.0 Maintenance Log.
- [x] Tách chuyên biệt `/writing` ([writing.html](file:///home/huy/Code/04_Personal/ielts-hub/web/writing.html), giữ `/practice` trả `200` cho link cũ), chuyển mặc định sang **Task 1 / Task 2**, giữ nguyên Daily Writing Log & History.
- [x] Cập nhật nav: `Today | Vocab | Listening | Reading | Writing | Speaking | Guide` và thêm thẻ **Reading Studio (Hold 7.0)** trên `/today`.
- [x] Tests: `test_reading.py` (`68/68` passed) + smoke check với bộ `data/ielts-pack/reading/` thật.

---

## Chặng 3.8 — CD-IELTS Mock Exam Center (`/exam`) `[x]`

- [x] **Migration #6:** bảng `mock_attempts` (lưu `skill`, `test_id`, `strict_mode`, `raw_score`, `max_score`, `band_score`, `subscores_json`, `answers_json`, `feedback_json`, `duration_sec`).
- [x] **Local CPU Listening Extractor** (`tools/cam_importer/extract_listening.py`, **0 quota API**): trích **17 đề thi thử Listening** (**12 MB**) gồm ảnh trang đề Part 1–4 + ảnh Answer Key + parsed Q1–40 (`Cam 16`: 4/4, `Cam 17`: 3/3, `Cam 18`: 4/4, `Cam 19`: 4/4, `Cam 15`: 2 đề không kèm key trong PDF gốc).
- [x] **Backend & AI Mock Graders:**
  - `hub/listening_exam_pack.py` (ẩn đáp án trước khi nộp, thang điểm Cambridge chính thức, chấp nhận đáp án cặp `A / E` & `t/f/ng`).
  - `hub/exam_service.py` (làm tròn IELTS chuẩn `.25→.5`, Band Readiness Dashboard ghép 4 kỹ năng vs mục tiêu `6.5`).
  - `hub/ai_provider.py`: `transcribe_audio_only()`, `evaluate_writing_mock()` (chấm 1 lượt cả 2 task, tính `(T1 + 2×T2)/3` bằng Python), `evaluate_speaking_mock()` (chấm 1 lượt cuối buổi Part 1–2–3 theo `FC/LR/GRA/PR*`, chiến lược *Simple & Fluent 6.5*).
  - `hub/routes/exam.py` (`/api/exam/*`) + tự đồng bộ streak (`dictation_sessions` `mode="exam"`, `reading_logs`, `practice_days`, `speaking_sessions` `mode="mock"`, `mistake_log`).
- [x] **Giao diện `/exam` (`exam.html`, `exam-studio.{css,js}`):** tab `Exam` riêng trên nav, Band Readiness Dashboard, 4 phòng thi Strict Mode (Listening tự chạy Part 1–4 + 2p check, khóa tua; Reading 60p chỉ cho Highlight vàng; Writing 60p chung 2 task + tắt spellcheck + autosave nháp; Speaking Part 1→2 [1p chuẩn bị + nháp + beep + 2p nói]→3), màn hình Review chi tiết + nút nhảy thẳng sang `/listening?track=...`.
- [x] **Bổ sung 100% đáp án & audio còn thiếu (`fill_missing_keys.py`, `fill_cam17_t4_audio.py`):**
  - Listening Exam **Cam 15–19:** **`20/20` đề đạt `40/40` đáp án** (`+52` Cam 16–19 từ ảnh key gốc via Gemini Vision, `+160` Cam 15 từ web + kiểm tra chéo AI với transcript/ảnh đề) — mọi câu AI đều gắn `aiKeys` → badge **`AI`** trên UI.
  - Reading **Cam 16/18/19:** **`12/12` đề đạt `40/40` đáp án** (`+32` từ ảnh key gốc via Gemini Vision, gắn badge **`AI`**).
  - Audio **Cam 7–19:** **`208/208` tracks** (`0` thiếu) — `cam17_t4_p2..4` được tổng hợp từ Audioscript chính thức trong PDF Cam 17 bằng giọng Anh-Anh `edge-tts` (`en-GB-SoniaNeural` / `en-GB-RyanNeural`), gắn cờ **`aiAudio: true`**.

---

## Chặng 3.9 — Giao diện CD-IELTS máy tính & Dropdown lưu lựa chọn `[x]`

- [x] **Hệ thống layout CD-IELTS dùng chung (`web/static/cd-ielts.{css,js}`):**
  - Thanh top bar tối sắc nét (đồng bộ light/dark), timer đếm ngược đổi màu (`<5p` vàng, `<1p` đỏ), chỉnh cỡ chữ (`A- / 100% / A+`).
  - Màn hình chia đôi **50/50 kéo thả thanh ngăn** (lưu tỷ lệ trong `localStorage`, double-click reset 50/50).
  - **Bottom Question Navigator Bar** cố định đáy (tab Part/Passage/Task + ô số câu `1..10` / `1..40` hiện trạng thái đã làm / đang chọn / gắn cờ Flag / đúng / sai + nút `← / →`).
  - Các phần log/history phụ (`Recent listening sessions`, `Reading 7.0 Maintenance Log`, `Daily Writing Log & History`) thu gọn vào ngăn `<details class="cd-drawer">` bên dưới.
- [x] **`/listening`:** thay sidebar 13 nút Cam bằng **dropdown gọn (`Cam ▾ · Test ▾ · Part ▾`)**, tự lưu & khôi phục lựa chọn gần nhất (`ielts-hub-listening-last` trong `localStorage`), chia đôi 50/50 cho chế độ `1 · Part Test (10Q)`.
- [x] **`/reading`:** dropdown `Cam 7–19 ▾ · Test 1–4 ▾` lưu lựa chọn (`ielts-hub-reading-last`), chia đôi Text/PDF + Answer Sheet, bottom bar `Passage 1–3 / Full` + `Q1–40`, **chế độ CD-IELTS tương tác (Phương án 1)** trên các đề có `structured` + **khóa tra từ điển khi Timer đang chạy** (chỉ mở lại khi Pause/Reset/hết giờ) + sửa chuẩn `NOTGIVEN` & chống chấm đúp `mcq_multi`.
- [x] **`/writing`:** chia đôi Đề bài/biểu đồ Task 1 (click phóng to) ↔ Khung viết toàn chiều cao tự lưu nháp (`localStorage` theo đề), bottom bar chuyển `Part 1 · Task 1` / `Part 2 · Task 2`.

### TODO — Chuyển đổi CD-IELTS tương tác cho Reading (Cam 7–19, `gemini-3.5-flash-lite` Free Tier)

> Chạy 1 lần duy nhất ra JSON cứng (lưu sau từng passage, tự bỏ qua đề đã xong nếu dừng giữa chừng). Không tốn quota AGY.

- [~] **Đợt 1 (Hôm nay — Cam 15–19, `20` đề / ~114 requests):** `cam19_t1` hoàn tất mẫu, đang chạy nốt 19 đề còn lại.
  ```bash
  /home/huy/Code/04_Personal/ielts-hub/tools/cam_importer/.venv/bin/python /home/huy/Code/04_Personal/ielts-hub/tools/cam_importer/extract_reading_structured.py --books 19 18 17 16 15
  ```
- [ ] **Đợt 2 (Hôm sau — Cam 11–14, `16` đề / ~96 requests):**
  ```bash
  /home/huy/Code/04_Personal/ielts-hub/tools/cam_importer/.venv/bin/python /home/huy/Code/04_Personal/ielts-hub/tools/cam_importer/extract_reading_structured.py --books 14 13 12 11
  rsync -az /home/huy/Code/04_Personal/ielts-hub/data/ielts-pack/reading/index.json huy@192.168.10.21:/home/huy/.local/share/ielts-hub/data/ielts-pack/reading/index.json
  rsync -az /home/huy/Code/04_Personal/ielts-hub/data/ielts-pack/reading/cam1[1-4] huy@192.168.10.21:/home/huy/.local/share/ielts-hub/data/ielts-pack/reading/
  ```
- [ ] **Đợt 3 (Ngày tiếp theo — Cam 7–10, `16` đề / ~96 requests):**
  ```bash
  /home/huy/Code/04_Personal/ielts-hub/tools/cam_importer/.venv/bin/python /home/huy/Code/04_Personal/ielts-hub/tools/cam_importer/extract_reading_structured.py --books 10 9 8 7
  rsync -az /home/huy/Code/04_Personal/ielts-hub/data/ielts-pack/reading/index.json huy@192.168.10.21:/home/huy/.local/share/ielts-hub/data/ielts-pack/reading/index.json
  rsync -az /home/huy/Code/04_Personal/ielts-hub/data/ielts-pack/reading/cam0[7-9] /home/huy/Code/04_Personal/ielts-hub/data/ielts-pack/reading/cam10 huy@192.168.10.21:/home/huy/.local/share/ielts-hub/data/ielts-pack/reading/
  ```

---

## Chặng 4 — AI Speaking Mode B (Realtime Voice) & Go-Live `[~]`

- [ ] Endpoint cấp ephemeral token backend cho **Gemini Live API** (`v1alpha`, `auth_tokens`).
- [ ] Giao diện gọi thoại realtime trực tiếp trên trình duyệt qua WebSocket (`BidiGenerateContentConstrained`), ngắt lời tự nhiên, cuối buổi tự gửi transcript chấm tổng kết theo rubric *Simple & Fluent 6.5*.
- [x] **Tính năng nhập `.apkg` trực tiếp (`d01f4f8`):** API `POST /api/anki/import-apkg`, CLI `python -m hub import-apkg`, và thanh upload ngay trên `/vocab` (`69/69` tests pass).
- [x] **Cutover production trên Raspberry Pi (`huy@192.168.10.21` / `pi-server`):**
  1. [x] Backup toàn bộ dữ liệu `english-hub` (`~/.local/share/english-hub/data.backup-20261224-103208`).
  2. [x] `rsync` code `ielts-hub` (`~/ielts-hub/`) + `data/ielts-pack/` (`770 MB`, đủ Cam 7–19 Listening, 12 đề Reading Cam 16/18/19, 8 ảnh biểu đồ Writing Task 1).
  3. [x] Chạy `import-from-hub` cho cả 3 tài khoản (`huy` `--copy-keys`, `test`, `tran.thi.sang`), giữ nguyên streak, AnkiWeb, Telegram, VAPID keys.
  4. [x] Import trực tiếp `Cambridge English Collocations in Use-Intermediate` (`1,218` thẻ, giới hạn `10 new/day`) vào `/vocab` của `huy` cạnh bộ `4000 Essential English Words`.
  5. [x] Cấu hình `~/.config/ielts-hub/hub.env` (`0600`) với `GEMINI_API_KEY`, `GROQ_API_KEY`, `TELEGRAM_BOT_TOKEN`.
  6. [x] Chạy `deploy/install-hub.sh --replace-old` → `ielts-hub.service` `active`, `english-hub.service` `inactive`, HTTP `200` trên cả `127.0.0.1:8090` và `https://pi-server.tailc7bedc.ts.net`.
