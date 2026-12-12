# Cloady Git application root: deploy/n8n (NOT the CRM root Compose).
# This is a reviewable deployment candidate, not authorization to deploy.
FROM docker.io/n8nio/n8n:2.50.9@sha256:04712e5f2308a6c102ac7ae8eaa733eafae2ef4270fc2333593da615ec4cc573
COPY --chown=node:node workflows /opt/field-automation/workflows
# Import is an explicit maintenance action; startup never activates workflows.

# Workflows are immutable. Runtime package installation is deliberately unavailable.
USER root
RUN node -e "const fs=require('node:fs'); for(const p of ['/usr/local/bin/npm','/usr/local/bin/npx','/usr/local/lib/node_modules/npm']) fs.rmSync(p,{recursive:true,force:true})"
USER node
