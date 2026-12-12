FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# 安装 Linux 中文字体（防止云端封面/片头/字幕中文乱码）与基础运行库
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-wqy-zenhei \
    fonts-wqy-microhei \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 云端免费容器精简安装（去掉重型 playwright 浏览器内核，保留 Dry-Run 与核心全链路）
COPY requirements.txt .
RUN grep -v "^playwright" requirements.txt > requirements.cloud.txt \
    && pip install --no-cache-dir -r requirements.cloud.txt

COPY app ./app
COPY static ./static
COPY demo_seed ./demo_seed
COPY .env.example ./.env.example

RUN mkdir -p /app/outputs

# 兼容 Hugging Face Spaces (默认 7860) 与 Render (自动注入 $PORT)
EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]
