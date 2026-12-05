# n8n MVP — Git deployment candidate (not deployed)

No CRM production configuration is changed by this directory. Approval to create
resources, connect a real mailbox, and install the Odoo addon is still required.

## Proposed smallest isolated profile

One n8n Community process, SQLite, persistent `/home/node/.n8n`, 0.25 vCPU / 1 GiB.
No Redis, second database service, or direct access to the CRM PostgreSQL/filestore.
SQLite is supported for single-process n8n. Do not scale this profile horizontally.
The selected 2.50.7 release is the tested candidate, not a claim that it is the latest
or that a production vulnerability review has been completed. The npm audit has unresolved
critical/high findings: this candidate is NO-GO for real data until reviewed. See
`docs/qa/n8n-dependency-audit.csv`.

Cloady read-only preview on 2026-12-04: its n8n **template** quoted **$1.39/month**
for 0.25 vCPU, 1 GiB RAM, 5 GiB persistent storage, increasing the workspace estimate
from **$11.25 to $12.64/month**. The template used 2.41.6. Managed backup was OFF.
This is NOT a final quote for this Git Compose definition; immediate charges,
backup destination/storage, tax and overages were not confirmed. No resources were
created and no charge was accepted. CRM RAM percentages alone do not prove spare
capacity. Do not colocate n8n inside the live CRM container.

## Git-based setup, only after approval

Cloady's Git build screen exposes Branch and Root Directory. Use the existing
repository, eventual approved `main`, root `deploy/n8n`. This keeps the CRM root
Compose and its Volumes untouched. Preview the complete Git resource quote and
approve the final price before Deploy. Verify single-replica updates and persistent
mount behavior with synthetic data before enabling a mailbox.

Set HTTPS hostname and a stable random N8N_ENCRYPTION_KEY in secret storage, not Git.
Create the owner securely and enable MFA. Keep the editor private/restricted to
operators; validate that Cloady can enforce this without exposing the CRM database.
The polling workflow requires no public inbound webhook. No credentials are embedded
in the image. Node execution and filesystem/community-package nodes are restricted.

The image carries an INACTIVE generated workflow at
`/opt/field-automation/workflows/mail-intake.json`. Configure a dedicated Gmail OAuth
credential (mail read + label modification, no send use), the Odoo HTTP header
credential, an intake label and an imported label. Use an HTTPS Odoo endpoint and
source `pilot-mail`. Put its bearer token only in the n8n credential store and Odoo
secret `FIELD_AUTOMATION_TOKEN_PILOT_MAIL`. A different source uses a different token.
Neither user's password nor an Administrator/Finance API key is used.

Import a reviewed, environment-configured copy using `n8n import:workflow --input=...`
during maintenance while the n8n process is stopped. Do not blindly import the
placeholder JSON over an active workflow. Preserve its stable workflow ID and
credential references; activate only after a synthetic acceptance run. Scheduled
polling has bounded batches/retries. CRM-Imported is added only AFTER Odoo confirms
receipt; failed deliveries remain eligible for a later poll. OAuth/live Gmail and
label permissions have NOT been connected or validated in this task.

## Updates, backup and rollback

1. Disable the Odoo source (new ingest/approvals pause), deactivate the n8n workflow,
   wait for executions to finish, then stop n8n. Do not run two writers on its SQLite.
2. Back up the entire stopped `.n8n` Volume (SQLite including WAL if present,
   binary data, settings). Save the encryption key separately in protected storage.
   Encrypt an external backup; a copy on the same Volume alone is not a backup.
3. Restore to an isolated local instance with triggers disabled and no mailbox/Odoo
   network access. Verify workflows, encrypted credentials and binary files together.
4. Update the same Git application with a pinned image and reviewed workflow bundle.
   Startup does not auto-import or activate workflows. Verify unchanged Volume,
   credential decryption and synthetic replay before activation.
5. If a migration fails, keep intake paused. Restore the pre-update SQLite+files
   and matching image/key in maintenance. Do not point an older n8n image at a
   database already migrated by a newer version.

Workflow/code updates use this same Git app, not a new app per release. This is the
planned supported Git path; an actual Cloady n8n Redeploy and backup/restore are still
acceptance gates because cloud deployment was not authorized.

## Odoo rollout gate

The new addon is `field_automation` 18.0.1.0.0, dependent on field_work_photos and
queue fix PR #28. Do not reuse an old hardcoded module startup list unnoticed: the
existing CRM Git supervisor must be extended/reviewed for initial addon installation
and its dynamic upgrades during a separately approved rollout. Install pinned
`pdfminer.six` from `scripts/automation/requirements.txt` without replacing the
existing reviewed crypto/Pillow libraries. Local PDF extraction runs in a separate,
CPU/memory/time-limited process with no service secrets in its environment.

References:
- https://docs.n8n.io/hosting/configuration/supported-databases-settings/
- https://docs.n8n.io/hosting/configuration/configuration-examples/encryption-key/
- https://docs.n8n.io/hosting/cli-commands/

Read-only Git preview finding (2026-12-04): selecting branch `feature/n8n-mail-intake-mvp` and root `deploy/n8n` still showed the root CRM Compose (Odoo + db, $2.78/month), not n8n. The wizard was cancelled. Root-directory controls exist, but correct subdirectory Compose discovery and its exact price have NOT been established; do not deploy that preview. A supported single-service Git configuration must be verified before any resource purchase.

### Gmail + WhatsApp extension

Both inactive workflows in `workflows/` share Odoo's intake and review UI. The Meta
callback terminates at the existing Odoo signature controller; n8n polls scoped
IDs and invokes processing. Import and activate `whatsapp-intake.json` only after
approved account setup and release gates. Meta secrets stay in Odoo, never workflow
exports. [Configuration, Coexistence and pricing](../../docs/qa/whatsapp-mvp.md).
Only the five required node types are allowed in the candidate runtime. This does
not clear the outstanding dependency/image security gate. No Cloady Git deployment
or charge has been verified for this service.
