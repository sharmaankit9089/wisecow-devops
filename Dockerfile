FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    bash cowsay fortune-mod fortunes-min python3-minimal libpython3-stdlib \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY server.py .
COPY --chmod=755 wisecow.sh .
USER 10001:10001
EXPOSE 4499
ENTRYPOINT ["./wisecow.sh"]
