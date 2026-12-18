# PeTTa on SWI-Prolog. Base pinned by digest; PeTTa pinned by tag + commit (build args).
FROM docker.io/library/swipl@sha256:6246ac3f1b9d326854c06ed237b06ffbd11adeab645aae9fec39cfcc9c6e42bd
ARG PETTA_COMMIT
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates time \
 && rm -rf /var/lib/apt/lists/*
RUN git clone https://github.com/trueagi-io/PeTTa.git /opt/PeTTa \
 && cd /opt/PeTTa && git checkout --detach "$PETTA_COMMIT" && git rev-parse HEAD > /opt/PeTTa.commit
WORKDIR /work
