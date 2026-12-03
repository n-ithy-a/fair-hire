# syntax=docker/dockerfile:1
FROM golang:1.26-alpine AS gosu
WORKDIR /src
ADD --checksum=sha256:33d7537d588ea49458b9509bcf4554bdf5ceacc66da71e5caa1058ea3b689c3b https://codeload.github.com/tianon/gosu/tar.gz/6456aaa0f3c854d199d0f037f068eb97515b7513 /tmp/gosu.tar.gz
RUN tar -xzf /tmp/gosu.tar.gz --strip-components=1     && CGO_ENABLED=0 go build -trimpath -o /out/gosu .

FROM postgres:16
# Keep the upstream entrypoint and rebuild its privilege-drop helper with a patched Go toolchain.
COPY --from=gosu /out/gosu /usr/local/bin/gosu
RUN gosu postgres id -un | grep -qx postgres
