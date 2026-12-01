ARG BUILD_FROM
FROM ${BUILD_FROM}

RUN apk add --no-cache python3 py3-yaml

ARG BUILD_VERSION=dev
ENV COMPANION_VERSION=${BUILD_VERSION}

# The web UI and the C# runtime that Companion copies into NetDaemon's app folder.
COPY app/ /app/
COPY runtime/ /runtime/
COPY --chmod=755 run.sh /run.sh
CMD [ "/run.sh" ]
