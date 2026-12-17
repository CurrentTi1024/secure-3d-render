FROM golang:1.24-bookworm@sha256:1a6d4452c65dea36aac2e2d606b01b4a029ec90cc1ae53890540ce6173ea77ac AS build
ENV CGO_ENABLED=0 GOBIN=/output
RUN go install github.com/minio/minio@RELEASE.2025-10-15T17-29-55Z
FROM alpine:latest@sha256:28bd5fe8b56d1bd048e5babf5b10710ebe0bae67db86916198a6eec434943f8b
COPY --from=build /output/minio /usr/local/bin/minio
ENTRYPOINT ["/usr/local/bin/minio"]
