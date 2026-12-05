# Cloady Git application root: deploy/n8n (NOT the CRM root Compose).
# This is a reviewable deployment candidate, not authorization to deploy.
FROM docker.n8n.io/n8nio/n8n:2.50.7
COPY --chown=node:node workflows /opt/field-automation/workflows
# Import is an explicit maintenance action; startup never activates workflows.
