FROM golang:1.25-bookworm AS build
WORKDIR /src
RUN git init && git remote add origin https://github.com/steipete/meowcaller.git \
    && git fetch --depth 1 origin cc50ab02964963d44925c1434528eedf501e848a \
    && git checkout --detach FETCH_HEAD
RUN CGO_ENABLED=0 go test ./cmd/meowcaller
RUN CGO_ENABLED=0 go build -trimpath -o /meowcaller ./cmd/meowcaller
COPY refresh-version.go conversation.go detector.go client.go lifecycle.go detector_test.go client_test.go lifecycle_test.go ./cmd/meowcaller/
COPY mp3-memory.go media-failure.go media-failure_test.go media-failure.patch signal-trace.patch ./
COPY caller-prep.go caller-prep_test.go caller-prep.patch ./
RUN sed -i '/case "notify":/i\	case "conversation":\n\t\treturn runConversation(ctx, args[1:], stderr)' cmd/meowcaller/main.go \
    && git apply --check media-failure.patch && git apply media-failure.patch \
    && git apply --check signal-trace.patch && git apply signal-trace.patch \
    && git apply --check caller-prep.patch && git apply caller-prep.patch \
    && gofmt -w cmd/meowcaller/conversation.go cmd/meowcaller/detector.go cmd/meowcaller/client.go cmd/meowcaller/lifecycle.go mp3-memory.go media-failure.go \
    && CGO_ENABLED=0 go test -run 'TestMediaFailureEndsCall|TestCallSignalTraceExcludesPayload|TestOutgoingPreparationPerDevice' . \
    && CGO_ENABLED=0 go test ./cmd/meowcaller \
    && CGO_ENABLED=0 go build -trimpath -o /meowcaller ./cmd/meowcaller

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/* && useradd --uid 10001 --create-home caller
COPY --from=build /meowcaller /usr/local/bin/meowcaller
USER caller
ENV MEOW_REFRESH_WA_VERSION=true
ENTRYPOINT ["meowcaller"]
