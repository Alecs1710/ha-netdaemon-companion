ARG BUILD_FROM
FROM ${BUILD_FROM}

RUN apk add --no-cache git

COPY --chmod=755 run.sh /run.sh
CMD [ "/run.sh" ]
