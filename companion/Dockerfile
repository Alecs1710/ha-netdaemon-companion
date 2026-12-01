ARG BUILD_FROM
FROM ${BUILD_FROM}

RUN apk add --no-cache git python3

COPY app/ /app/
COPY --chmod=755 run.sh /run.sh
CMD [ "/run.sh" ]
