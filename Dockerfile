FROM docker.m.daocloud.io/library/python:3.12-alpine
ENV TZ=Asia/Shanghai \
    PYTHONUNBUFFERED=1 \
    YSP_DATA_DIR=/app/data
# 国内网络优先走阿里云 Alpine 镜像源；镜像源不可用（如海外主机）时自动回退官方源
RUN if [ -f /etc/apk/repositories ]; then sed -i 's#dl-cdn.alpinelinux.org#mirrors.aliyun.com#g' /etc/apk/repositories; fi && \
    (apk add --no-cache nodejs ffmpeg tzdata ca-certificates || \
     (if [ -f /etc/apk/repositories ]; then sed -i 's#mirrors.aliyun.com#dl-cdn.alpinelinux.org#g' /etc/apk/repositories; fi && \
      apk add --no-cache nodejs ffmpeg tzdata ca-certificates)) && \
    cp /usr/share/zoneinfo/Asia/Shanghai /etc/localtime && \
    echo "Asia/Shanghai" > /etc/timezone && \
    mkdir -p /app /app/data
WORKDIR /app

COPY hongkong.py /app/hongkong.py
COPY main.py /app/main.py

EXPOSE 8767
VOLUME ["/app/data"]

CMD ["sh", "-c", "mkdir -p /app/data && chmod -R 777 /app/data 2>/dev/null || true; exec python3 /app/main.py 8767"]
