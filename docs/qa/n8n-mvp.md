# Mail/PDF automation MVP — acceptance record

Date: 2026-12-04. Development and synthetic data only. No deployment/merge/purchase.

## Verified baseline and scope

- `main`: 5498c9e8494a782b0c4ae043cede5b9b5b489ac6, field_work_photos 18.0.18.0.1.
- Queue fix PR #28 remains OPEN at de3d203340b375591aa8beaf981588fa81302a9e;
  its module is 18.0.18.0.2. This feature branch is stacked on that branch, not a
  second implementation of its queue logic. Merge ordering is a release gate.
- Live Git app `odoo-crm-git` was Running, last deployment shown 22f600f / PR #27.
  A fresh database installed-version query was NOT obtained: Apps detail access
  was denied and terminal input did not execute the read-only helper correctly.
  Do not claim PR #28 or 18.0.18.0.2 is live. Production was not changed.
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
  rejected. PDF fingerprints flag cross-message duplicates. Approval is idempotent.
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
| Odoo model/security regression | 17 focused tests passed, 0 failures/errors |
| Real n8n normalizer + authenticated HTTP twice | Passed on synthetic MIME/PDF fixture |
| Hebrew details extracted from PDF alone | Passed after correcting RTL extraction |
| Browser approval and screenshots | Pending CI; local Chromium unavailable (download returned 403) |
| Live mailbox/OAuth, Cloady n8n deploy/redeploy | Not performed / requires separate approval |
| Production installed module version | Not freshly verified; last deployed commit observed only |

Focused CI: `.github/workflows/automation-mvp.yml`. Artifacts include model logs,
synthetic-only n8n log, UI screenshots and `result.json`. Existing CRM CI is left
unchanged. No historical Production tests were rerun.

## Hosting decision

See `deploy/n8n/README.md`. Template preview: +$1.39/month, workspace $12.64/month
before external backup/tax/overages. Exact Git profile quote and immediate charge
not yet confirmed. Existing spare capacity was not proven; do not share live CRM
process/memory/database credentials just to avoid a small separate service.

## Release gates

1. Review/merge dependency PR #28 and this feature PR separately (not authorized now).
2. Verify Production's installed versions and complete targeted CI/UI acceptance.
3. Approve exact Git hosting price, private editor access, persistent backup/restore.
4. Review existing CRM supervisor's initial installation/upgrade of this new addon.
5. Configure a dedicated service identity, secret, reviewer and labelled test mailbox.
6. Run synthetic live-mail acceptance + one same-app Git Redeploy before real intake.
