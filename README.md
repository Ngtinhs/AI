# AI English Learning Assistant – Your Personal English Tutor

Ứng dụng học tiếng Anh: làm Placement Test để biết trình độ (A1–B2), học qua video YouTube với bài học do AI tạo (GPT-6-Luna qua API của khóa học) (Summary, Vocabulary, Key Sentences, Quiz).

Tính năng AI theo lộ trình khóa học:

| Tuần | Kỹ thuật | Trong ứng dụng |
|---|---|---|
| 1 | OpenAI API, prompt design | Tạo bài học từ transcript (`services/llm_service.py`) |
| 2 | Function calling, retry, validation, moderation, Llama 3 | AI Tutor chat gọi tool (`services/tutor_chat_service.py`), retry backoff (`utils/retry.py`), kiểm duyệt tin nhắn (`services/moderation_service.py`), Llama 3 qua Hugging Face |
| 3 | Embeddings, semantic search, Hugging Face TTS | Tìm kiếm theo nghĩa trong bài đã học (`services/search_service.py`), nút 🔊 nghe phát âm (`services/tts_service.py`) |

## 1. Yêu cầu

- Python 3.11+
- API Key do khóa học cấp (trang Create New API Key, Manual · Japan · GPT-6-Luna)
- (Tùy chọn) API Key thứ hai cho model `text-embedding-3-small` để tìm kiếm theo nghĩa
- (Tùy chọn) Token Hugging Face để dùng Llama 3 trong AI Tutor
- Video YouTube có phụ đề mà `youtube-transcript-api` có thể truy cập

## 2. Cài đặt trên Windows

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Text-to-Speech chạy trên máy (tùy chọn, khoảng 250MB; không cài thì app vẫn chạy, chỉ ẩn nút 🔊):

```powershell
pip install -r requirements-tts.txt
```

Lần đầu bấm 🔊, model `facebook/mms-tts-eng` (~150MB) được tải về `~/.cache/huggingface` và nạp mất khoảng 20–30 giây; các lần sau chưa tới 1 giây mỗi câu.

Sao chép `.env.example` thành `.env`, sau đó điền API Key:

```env
LLM_API_KEY=your_real_api_key
LLM_BASE_URL=https://aiportalapi.stu-platform.live/jpe
LLM_MODEL=GPT-6-Luna

# Tùy chọn
EMBEDDING_API_KEY=your_embedding_api_key   # tìm kiếm theo nghĩa
HF_TOKEN=hf_...                            # Llama 3 trong AI Tutor
MODERATION_ENABLED=true
```

| Biến | Thiếu thì |
|---|---|
| `EMBEDDING_API_KEY` | Ẩn tìm kiếm theo nghĩa; AI Tutor báo không tìm được |
| `HF_TOKEN` | AI Tutor chỉ dùng GPT-6-Luna |
| Thư viện TTS | Ẩn nút 🔊 |

## 3. Chạy ứng dụng

```powershell
streamlit run app.py
```

Trình duyệt thường mở tại `http://localhost:8501`.

## 4. Chạy kiểm thử

```powershell
pip install -r requirements-dev.txt   # một lần, cài thêm pytest
python -m pytest -q
```

Test không gọi API thật. Test Text-to-Speech với model thật: `$env:RUN_TTS_MODEL_TEST="1"; python -m pytest tests/test_tts_service.py`.

Đo thời gian xử lý YouTube (cần API key): xem `docs/week2/07_performance_benchmark.md`.

## 5. Cấu trúc thư mục

```
app.py                  # Khởi chạy + sidebar điều hướng
views/                  # Mỗi file là một trang (Dashboard, Placement Test, ...)
components/             # Thành phần giao diện dùng chung (nút nghe phát âm)
services/               # Xử lý nghiệp vụ (YouTube, AI model, chấm điểm, SQLite, profile, phiên đăng nhập,
                        #   AI Tutor chat, embeddings, tìm kiếm theo nghĩa, kiểm duyệt, Text-to-Speech)
models/                 # Pydantic schema
prompts/                # Prompt cho AI model
utils/                  # Hàm tiện ích (validate URL, đo thời gian, giờ hiện tại, UI dùng chung)
content/                # Question Bank của Placement Test
data/                   # Database SQLite app.db (tự tạo, không đưa lên Git)
scripts/                # Script benchmark, script chuyển dữ liệu JSON cũ sang SQLite
tests/                  # Unit test
docs/week2/             # Tài liệu Week 2
```

## 6. Luồng YouTube Learning

1. Kiểm tra URL và lấy video ID (`utils/validators.py`).
2. Lấy transcript tiếng Anh (`services/youtube_service.py`) – có cache.
3. Ghép prompt (`prompts/tutor_prompt.py`) và gọi AI model (`services/llm_service.py`) – có cache.
4. Pydantic kiểm tra cấu trúc phản hồi.
5. Hiển thị Summary, Vocabulary, Key Sentences, Quiz và thời gian xử lý từng bước.
6. Đã đăng nhập: lưu bài học, rồi tạo embedding cho tóm tắt, từ vựng, câu mẫu (một request cho cả bài) để tìm kiếm theo nghĩa.

## 7. AI Tutor (function calling)

1. Tin nhắn được kiểm duyệt bằng LLM (API khóa học không có endpoint `/moderations`). Lỗi khi kiểm duyệt thì cho qua và ghi log.
2. GPT-6-Luna nhận lịch sử chat + danh sách tool qua Responses API (streaming):
   `get_learner_profile`, `list_saved_lessons`, `get_lesson_details`, `search_learned_content`.
3. Model yêu cầu gọi tool → app chạy tool trên SQLite / embeddings → gửi kết quả lại → model trả lời. Tối đa 4 vòng.
4. Llama 3 (Hugging Face router) không dùng tool: profile, bài gần đây và nội dung liên quan được đưa sẵn vào system prompt.
5. Chế độ "Luyện hội thoại": AI trả lời ngắn bằng tiếng Anh, sửa lỗi câu của học viên và đọc to câu trả lời.
6. Đã đăng nhập: mỗi lượt hỏi - đáp thành công được lưu vào SQLite (bảng `chat_sessions`, `chat_messages`); thanh bên liệt kê 30 cuộc trò chuyện gần nhất để mở lại hoặc xóa. Khách: chỉ giữ trong phiên.

Lưu ý với API khóa học: Chat Completions không chuyển kết quả tool cho model, nên function calling dùng Responses API; item `function_call` gửi lại chỉ được chứa `type`, `call_id`, `name`, `arguments`.

## 8. Tìm kiếm theo nghĩa (embeddings)

- Model `text-embedding-3-small` (1536 chiều), vector chuẩn hóa lưu dạng float32 trong bảng `embeddings` của SQLite.
- Tìm kiếm: cosine similarity bằng numpy trên vector của chính người dùng, bỏ kết quả dưới 0.3 và kết quả trùng.
- Bài học lưu trước khi có tính năng (hoặc khi đổi model embedding): bấm "Lập chỉ mục ngay" ở trang Progress, mọi bài được gửi chung theo lô.
- Đo trên máy dev: lập chỉ mục 2 bài (22 đoạn) ~2 giây; mỗi lần tìm ~0.3 giây.

## 9. Lưu ý

- Không đưa file `.env` lên GitHub.
- Không phải video nào cũng có transcript truy cập được.
- Bài học YouTube được tạo theo trình độ từ Placement Test. Chưa làm test thì dùng A2.
- Không đăng nhập vẫn dùng được ứng dụng và làm test, nhưng kết quả và bài học chỉ được lưu khi đăng nhập. Mật khẩu được băm (xem `docs/week2/09_authentication.md`).
- Dữ liệu lưu trong SQLite `data/app.db` (có sẵn trong Python, không cần cài thêm). Xem `docs/week2/05_json_data_structure.md`.
- File database sẽ mất nếu deploy trên nền tảng không lưu file lâu dài (ví dụ Streamlit Community Cloud).
- LLM có thể mắc lỗi; cần kiểm tra nội dung học liệu trước khi sử dụng chính thức.

## 10. Deploy lên server bằng Docker

Yêu cầu server: Docker + Docker Compose (plugin `docker compose`).

```bash
git clone <repo-url> && cd aia20_group06_anhemchicot
cp .env.example .env        # rồi điền LLM_API_KEY
docker compose up -d --build
# Bật Text-to-Speech (image lớn hơn ~1GB):
# WITH_TTS=1 docker compose up -d --build
```

Mở `http://<ip-server>:8501`. Các lệnh thường dùng:

| Việc | Lệnh |
|---|---|
| Cập nhật code mới | `git pull && docker compose up -d --build` |
| Xem log | `docker compose logs -f app` |
| Dừng | `docker compose down` (dữ liệu vẫn còn trong volume) |
| Sao lưu database | `docker compose cp app:/app/data/app.db ./app.db.bak` |

Lưu ý:
- Database nằm trong volume `app-data`. **Đừng** chạy `docker compose down -v` nếu không muốn xóa dữ liệu.
- YouTube thường chặn IP của các cloud lớn (AWS, GCP, Azure...). Nếu lấy transcript bị lỗi "blocked" trên server
  dù chạy local vẫn được, cần chạy ở server có IP khác hoặc cấu hình proxy cho `youtube-transcript-api`.
- Nếu đặt sau reverse proxy (Nginx...), cần bật hỗ trợ WebSocket cho đường dẫn `/_stcore/stream`.
