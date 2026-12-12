**Release hold**. The review profile has no published port, uses loopback only and disables the UI. Earlier preview and setup notes below refer to the older web profile. Do not expose the editor or rely on this profile for OAuth enrollment. Require protected administration and restricted egress before any live use.

# n8n MVP — Git deployment candidate (not deployed)

No CRM production configuration is changed by this directory. Approval to create
resources, connect a real mailbox, and install the Odoo addon is still required.

## Verified Cloady preview · 2026-12-12

Git branch deploy/n8n-only, root blank, manual deployment, one n8n service.
Preview showed 0.25 CPU, 1 GB RAM, 1 GB storage and $1.39/month or $1.99 with seven daily restore points.
Workspace total did not update when backups were selected. Do not accept billing without a final quote.
Promote the reviewed deploy/n8n tree to the dedicated branch by a fast-forward commit only.
Check the branch root tree SHA equals the reviewed subdirectory SHA. Never merge this isolated layout into main.
Require private ingress before initial owner setup. Configure MFA and test unauthorized access, protect
the callback separately, restrict outbound destinations, keep diagnostics and runtime installations off.
The environment-driven MFA enforcement feature requires a qualifying license. Do not rely on it for Community.
Keep an independent encrypted offline copy of the whole volume including SQLite, WAL and binary data,
and separately escrow the stable encryption key. Test restoration in isolation before real accounts.
Record the previous tree and image. A rollback after a DB migration needs a matched backup.
Do not start the old and new processes together.

## Proposed smallest isolated profile

One n8n Community process, SQLite, persistent `/home/node/.n8n`, 0.25 vCPU / 1 GiB.
No Redis, second database service, or direct access to the CRM PostgreSQL/filestore.
SQLite is supported for single-process n8n. Do not scale this profile horizontally.
The digest-pinned 2.50.9 release is the tested candidate, not a claim that it is the latest
or that a production vulnerability review has been completed. The npm audit has unresolved
critical/high findings: this candidate is NO-GO for real data until reviewed. See
`docs/qa/n8n-image-review.csv`.

## Git-based setup, only after approval

Use branch deploy/n8n-only with blank root and no Compose path override. Select manual deployments.
Stop unless preview explicitly lists only n8n, port 5678, one persistent n8n-data
mount, the correct commit and the approved price including backups. Never change the CRM root.
CI verifies rendered Compose and the image. Operator verification on Cloady is still required.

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

See the [installation and upgrade plan](../cloady/README.md#optional-automation-intake).
Use field_automation 18.0.1.2.1 only after field_work_photos 18.0.18.0.2.
The CRM image includes the pinned local PDF dependency. Installation is opt-in.
The existing supervisor handles version checks, maintenance and backup.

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
