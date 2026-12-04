FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai

WORKDIR /app

# 层1 系统包：很少变，单独一层
# 腾讯云主机 DNS 对 deb.debian.org 只回 IPv6（无 v6 路由会挂死 apt），
# 故换腾讯镜像并强制 IPv4
RUN sed -i 's|deb.debian.org|mirrors.tencent.com|g; s|security.debian.org|mirrors.tencent.com|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::ForceIPv4=true update \
    && apt-get -o Acquire::ForceIPv4=true install -y --no-install-recommends tzdata curl \
    && rm -rf /var/lib/apt/lists/*

# 层2 依赖：只 COPY 清单，requirements.txt 不变则整层缓存命中
COPY requirements*.txt ./
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -i https://pypi.tuna.tsinghua.edu.cn/simple \
    --trusted-host pypi.tuna.tsinghua.edu.cn \
    -r requirements.txt

# 层3 源码：日常只改代码时，上面两层直接复用，这里只重新 COPY 2M 左右
# 具体收录哪些内容由 .dockerignore 决定（排除 .venv/.env/日志/uploads 等）
COPY . .

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
