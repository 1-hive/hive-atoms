# CeTTa (C). Base pinned by digest; CeTTa pinned by commit (no tags upstream).
FROM docker.io/library/gcc@sha256:ae5dd864170e7b0829922d8f25a9bf69443d304ef2b86aef6f86b858a4899779
ARG CETTA_COMMIT
RUN apt-get update && apt-get install -y --no-install-recommends python3-dev libgmp-dev pkg-config time \
 && rm -rf /var/lib/apt/lists/*
RUN git clone https://github.com/zariuq/CeTTa.git /opt/CeTTa \
 && cd /opt/CeTTa && git checkout --detach "$CETTA_COMMIT" && git rev-parse HEAD > /opt/CeTTa.commit \
 && make -j8 && ./cetta -e '!(+ 1 2)'
WORKDIR /work
