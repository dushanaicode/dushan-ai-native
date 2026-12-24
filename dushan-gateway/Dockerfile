FROM rust:1.98-slim-bookworm@sha256:ff521445a372125ed4f76e1453a1f8098f2d05332d1601d30db1c1f62757e730 AS builder
WORKDIR /build
ENV CARGO_HOME=/build/Temp/cargo TMPDIR=/build/Temp TMP=/build/Temp TEMP=/build/Temp
COPY Cargo.toml Cargo.lock ./
COPY crates ./crates
RUN --mount=type=cache,id=dushan-gateway-cargo,target=/build/Temp/cargo \
    --mount=type=cache,id=dushan-gateway-target,target=/build/Temp/target \
    cargo build --locked --release --target-dir /build/Temp/target -j 2 && \
    cp /build/Temp/target/release/dushan-gateway /build/dushan-gateway

FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
COPY --from=builder /build/dushan-gateway /usr/local/bin/dushan-gateway
USER 10001:10001
EXPOSE 8080 9090
ENTRYPOINT ["dushan-gateway"]
