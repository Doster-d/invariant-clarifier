FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c

RUN groupadd --gid 10001 task && useradd --uid 10001 --gid task --no-create-home task \
    && install -d -o task -g task /workspace /workspace/out
WORKDIR /workspace
COPY workspace/context.txt /workspace/context.txt
