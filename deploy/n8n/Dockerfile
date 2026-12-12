# Cloady Git application root: deploy/n8n (NOT the CRM root Compose).
# This is a reviewable deployment candidate, not authorization to deploy.
FROM docker.io/library/alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf AS patchtools
RUN apk add --no-cache apk-tools-static && mkdir /patch && cp -r /etc/apk/keys /sbin/apk.static /patch/ && \
    echo 'https://dl-cdn.alpinelinux.org/alpine/v3.24/main' > /patch/repositories

FROM docker.io/n8nio/n8n:2.50.9@sha256:04712e5f2308a6c102ac7ae8eaa733eafae2ef4270fc2333593da615ec4cc573
COPY --chown=node:node workflows /opt/field-automation/workflows
# Import is an explicit maintenance action; startup never activates workflows.

# Workflows are immutable. Runtime package installation is deliberately unavailable.
USER root
# Only same-series signed Alpine runtime fixes. No package manager in final layer.
RUN --mount=type=bind,from=patchtools,source=/patch,target=/patch \
    /patch/apk.static --no-cache --no-scripts --keys-dir /patch/keys --repositories-file /patch/repositories \
    add libcrypto3=3.5.10-r0 libssl3=3.5.10-r0 libxml2=2.13.9-r5
RUN node -e "const fs=require('node:fs'); for(const p of ['/usr/local/bin/npm','/usr/local/bin/npx','/usr/local/lib/node_modules/npm']) fs.rmSync(p,{recursive:true,force:true})"
USER node
