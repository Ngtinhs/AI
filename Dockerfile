FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Cài thư viện trước khi copy code để Docker dùng lại layer này khi chỉ sửa code.
COPY requirements.txt requirements-tts.txt ./
RUN pip install -r requirements.txt

# Text-to-Speech (tùy chọn): docker compose build --build-arg WITH_TTS=1
# Cài torch bản CPU trước, nếu không pip sẽ tải bản CUDA vài GB.
ARG WITH_TTS=0
RUN if [ "$WITH_TTS" = "1" ]; then \
        pip install torch --index-url https://download.pytorch.org/whl/cpu \
        && pip install -r requirements-tts.txt; \
    fi

COPY . .

# Không chạy bằng root. Thư mục data/ chứa SQLite, được mount volume ở docker-compose.yml.
# Tạo sẵn thư mục cache Hugging Face để volume mới mount vào có quyền ghi của appuser.
RUN useradd --create-home --uid 1000 appuser \
    && mkdir -p data /home/appuser/.cache/huggingface \
    && chown -R appuser:appuser data /home/appuser/.cache
USER appuser

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8501/_stcore/health')"

CMD ["streamlit", "run", "app.py", \
     "--server.address=0.0.0.0", \
     "--server.port=8501", \
     "--server.headless=true", \
     "--browser.gatherUsageStats=false"]
