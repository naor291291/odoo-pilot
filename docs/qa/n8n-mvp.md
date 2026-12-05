# Mail/PDF automation MVP — acceptance record

Date: 2026-12-04. Development and synthetic data only. No deployment/merge/purchase.

## Verified baseline and scope

- `main`: 5498c9e8494a782b0c4ae043cede5b9b5b489ac6, field_work_photos 18.0.18.0.1.
- Queue fix PR #28 remains OPEN at de3d203340b375591aa8beaf981588fa81302a9e;
  its module is 18.0.18.0.2. This feature branch is stacked on that branch, not a
  second implementation of its queue logic. Merge ordering is a release gate.
- Live Git app `odoo-crm-git` was Running, last deployment shown 22f600f / PR #27.
  Cloady Database read-only SQL confirmed database `field_crm`, installed
  `field_work_photos` **18.0.18.0.1**; no `field_automation` installation was returned.
  PR #28 / 18.0.18.0.2 is not live. No Production records or configuration changed.
- Existing CRM models, ACLs, financial methods, documents, currency and dashboard
  computations are reused, not replaced. Existing custom module version is unchanged.

## Minimal implementation: two new models

| Model | Purpose |
|---|---|
| field.automation.source | Company-scoped source, dedicated service identity, on/off, tracked changes |
| field.automation.intake | Immutable event/payload, extracted draft, errors, review/approval, linked work/history |

Reuse `res.partner` (name/phone/email/company/lang), `crm.lead` (`is_field_service`,
`partner_id`, `name`, `phone`, `field_site_address`, `field_work_description`),
`ir.attachment` (private original PDF), `mail.thread` (audit). Queue comes from
existing computed `field_work_queue`; no manual queue/state is written. Existing
financial document/history/payment models are not written at all.

## Flow

```mermaid
flowchart TD
    A[Labelled email with PDF] --> B[n8n polling and bounded payload]
    B --> C[Authenticated Odoo intake]
    C --> D{Duplicate or missing data?}
    D -->|Yes| E[Hebrew review and correction]
    D -->|No| E
    E --> F{Human approval}
    F -->|Reject| G[Retained audit history]
    F -->|Approve| H[Match or create client and work]
    H --> I[Private original PDF and computed queue]
```

All documents are **source drafts**, not invoices/receipts and not debt. No AI,
OCR, WhatsApp, Morning, email sending, bank/payment action or live mailbox is enabled.
Future channels can submit the same versioned intake schema with separate source
credentials; business calculations stay in Odoo.

## Extraction limits

Deterministic Hebrew labelled fields in plain email or text-layer PDFs. PDF text is
read locally with pdfminer.six; the existing Odoo PDF reader validates structure.
Up to three PDFs, total 8 MiB, up to 20 pages each, payload 12 MiB; parser subprocess
has 256 MiB address space, 5 CPU seconds, 10 seconds wall time. No uploaded code runs.
Conflicting/missing fields and scanned PDFs need human completion. Arbitrary natural
language and scanned handwriting are NOT represented as automatically understood.
The original PDF is attached byte-for-byte only after approval. Unparseable PDFs
block approval. Transport/OAuth errors which cannot reach Odoo remain in n8n's
execution history; no Odoo UI can report receipt of an event it never received.

## Security/reliability

- Per-source bearer secret in environment/n8n encrypted credentials, never Git.
- Source account has only intake permissions, no internal/portal/Finance/Settings
  role, no direct client/work/payment/user creation. All business writes occur under
  the approving dispatcher's existing ACLs and record rules.
- Source/company cannot be reassigned after intake. Portal users cannot read drafts.
- Same source+provider event ID is unique; a different payload with that ID is
  rejected. PDF fingerprints flag cross-message duplicates, including a repeated PDF accompanied by additional files. Approval is idempotent.
- Odoo row locks and company-source revision writes serialize matching under
  PostgreSQL repeatable-read; transaction conflicts are retried by Odoo. No direct
  database writes are used; SQL is only used for locking. Client matching is bounded
  to 2,000 candidates in the pilot and never silently picks an ambiguous client.
- Existing customer fields are not overwritten. Completed draft/history is immutable.
- n8n workflow is inactive in Git, ACKs mail after receipt only, retries three times,
  and retains failed source mail for future polling. Oversized/unsupported payloads
  require operator handling; real Gmail/OAuth/labels remain an external acceptance gate.
- Neither API tokens nor Production secrets are included in screenshots or logs.

## Verification (updated after execution)

| Check | State |
|---|---|
| Odoo model/security regression | 18 focused tests passed, 0 failures/errors |
| Real native Gmail MIME adapter + n8n normalizer/HTTP | Passed on synthetic MIME/PDF fixture; live Gmail not connected |
| Lost ACK, retry, concurrent approvals | Passed locally: no duplicate intake/client, separate legitimate works |
| Hebrew details extracted from PDF alone | Passed after correcting RTL extraction |
| Browser approval and screenshots | PASS in GitHub Actions run 47373941505 at code commit 2f506965; local Chromium unavailable |
| Live mailbox/OAuth, Cloady n8n deploy/redeploy | Not performed / requires separate approval |
| Production installed module version | Verified read-only: field_crm / installed 18.0.18.0.1 |

Focused CI: `.github/workflows/automation-mvp.yml`. Artifacts include model logs,
synthetic-only n8n log, UI screenshots and `result.json`. Existing CRM CI is left
unchanged. No historical Production tests were rerun.

## Hosting decision

See `deploy/n8n/README.md`. Template preview: +$1.39/month, workspace $12.64/month
before external backup/tax/overages. Exact Git profile quote and immediate charge
not yet confirmed. Existing spare capacity was not proven; do not share live CRM
process/memory/database credentials just to avoid a small separate service.

## Bugs found and fixed during acceptance

- Odoo 18 request wrapper does not expose `.stream`: switched to its bounded, cached `get_data`, preserving body across transaction retries.
- PDF reader produced visually reordered Hebrew: use a bounded local pdfminer worker for logical Unicode.
- Generic CRM action opened the legacy seven-stage form: reuse `action_open_field_workspace()` and explicitly test the central workcard.
- Review form reused generic LTR styling: scoped RTL and the existing field-work design, with Hebrew metadata labels.

## Release gates

1. Review/merge dependency PR #28 and this feature PR separately (not authorized now).
2. Verify Production's installed versions and complete targeted CI/UI acceptance.
3. Approve exact Git hosting price, private editor access, persistent backup/restore.
4. Review existing CRM supervisor's initial installation/upgrade of this new addon.
5. Configure a dedicated service identity, secret, reviewer and labelled test mailbox.
6. Run synthetic live-mail acceptance + one same-app Git Redeploy before real intake.

Read-only Git preview finding (2026-12-04): selecting branch `feature/n8n-mail-intake-mvp` and root `deploy/n8n` still showed the root CRM Compose (Odoo + db, $2.78/month), not n8n. The wizard was cancelled. Root-directory controls exist, but correct subdirectory Compose discovery and its exact price have NOT been established; do not deploy that preview. A supported single-service Git configuration must be verified before any resource purchase.

## n8n dependency gate (npm installation, 2026-12-04)

`npm audit --omit=dev` on tested n8n 2.50.7 reports 152 package-level findings:
30 critical, 75 high, 45 moderate, 2 low. These include propagated/transitive
findings and are NOT 152 unique CVEs or proof all paths are exploitable. See
[n8n-dependency-audit.csv](n8n-dependency-audit.csv). Critical root dependencies
include fast-xml-parser, form-data and tar; many propagated paths are AWS/AI nodes
unused by this MVP. Unused is not accepted as proof of non-exploitability.

No `npm audit fix --force` or downgrade was performed. The registry's current tags
returned latest 2.50.7 / stable 2.49.9, while its proposed audit fix was 2.22.6;
this inconsistency must be resolved against vendor advisories and the actual
container image before deployment. For now: synthetic isolated development only,
NO-GO for hosting with real mailbox/customer data until image/path triage and fixes.

## Final CI disposition — 2026-12-04

Code commit `2f506965`:
- [MVP acceptance](https://github.com/naor291291/odoo-pilot/actions/runs/47373941505): PASS, 18 focused model/permission tests plus real n8n/native Gmail MIME fixture/browser approval. Reviewer uses Dispatcher without an extra Contacts Manager grant.
- [Synthetic screenshots and logs](https://github.com/naor291291/odoo-pilot/actions/runs/47373941505/artifacts/15862061377), retained until 2026-12-18.
- [Security workflow](https://github.com/naor291291/odoo-pilot/actions/runs/47373941589): PASS. This does not clear the separate n8n dependency release gate above.
- [Existing CRM workflow](https://github.com/naor291291/odoo-pilot/actions/runs/47373941777): FAIL. All 269 Odoo model tests passed, but `scripts/check_crm_ui.py:230` failed to open the central workcard after Enter on the today-agenda button at mobile width. The same failure occurred in run 47373245469. This suite does not install field_automation; the new addon's browser-to-workcard test passes. The inherited CRM navigation failure remains open, not waived or hidden. Subsequent backup/restore and visual-report steps were skipped by CI.

PR #29 remains draft: synthetic MVP demonstrated, not ready for merge/deployment. Resolve the inherited navigation failure in the queue/CRM baseline, the n8n dependency gate and Git hosting discovery before release. Live Gmail delivery/OAuth, scanned-PDF OCR and external integrations remain untested or intentionally deferred. No Production changes or charges occurred.

This final evidence update changes documentation only; CI is not rerun for it. The tested executable code remains 2f506965.

## Scope extension — 2026-12-05

The current work extends the same two models to Gmail + WhatsApp. See
[WhatsApp MVP implementation, account requirements and costs](whatsapp-mvp.md).
The previous Gmail-only scope and 152-package audit snapshot above are historical;
the current audit is 158 package-level findings (30 critical / 78 high), with direct
advisory/path triage in [n8n-root-advisory-triage.csv](n8n-root-advisory-triage.csv).
No real-data deployment is approved. Final executable test results are in PR #29.
