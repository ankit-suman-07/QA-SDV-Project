FROM rust:1.94.0-bookworm@sha256:365468470075493dc4583f47387001854321c5a8583ea9604b297e67f01c5a4f AS build
RUN apt-get update && apt-get install -y --no-install-recommends cmake pkg-config libssl-dev && rm -rf /var/lib/apt/lists/*
WORKDIR /rpc
COPY Cargo.toml Cargo.lock build.rs health.proto ./
COPY src ./src
RUN rustc -Vv && cargo test --locked --release && cargo build --locked --release
FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends libssl3 && rm -rf /var/lib/apt/lists/*
COPY --from=build /rpc/target/release/vehicle-health-rpc /usr/local/bin/
USER 65532:65532
ENTRYPOINT ["vehicle-health-rpc"]
