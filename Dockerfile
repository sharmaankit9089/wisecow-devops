FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
RUN apt-get update && apt-get install -y --no-install-recommends \
    bash cowsay fortune-mod fortunes-min python3-minimal libpython3-stdlib \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY server.py .
COPY --chmod=755 wisecow.sh .
USER 10001:10001
EXPOSE 4499
ENTRYPOINT ["./wisecow.sh"]
