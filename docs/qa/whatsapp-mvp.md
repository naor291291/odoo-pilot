# Gmail + WhatsApp MVP — 2026-12-12

Development only, PR #29 on PR #28. No real account connection, production changes,
number migration, paid resources, outbound messages or external AI calls.
Optional addon target: `field_automation 18.0.1.1.0`. CRM target remains the existing
queue-fix `field_work_photos 18.0.18.0.2`; main/Production were not upgraded.

## One intake and two existing models

```mermaid
flowchart TD
  G[Gmail polling in n8n] --> I[Odoo intake]
  W[Meta signed webhook] --> V[Existing Odoo signature controller]
  V --> P[Durable pending intake]
  N[n8n scheduled processor] --> P
  P --> M[Bounded Cloud API media GET]
  M --> I
  I --> R[Hebrew review and duplicate check]
  R --> E[Link existing work]
  R --> C[Create customer and work]
  E --> Q[Existing computed queues]
  C --> Q
```

No additional models. Source gains channel and unique Meta phone ID; intake gains
pending processing, immutable provider event, bounded attempt count and explicit
existing-work selection. Existing source on/off/history/error/retry UI is reused.

The public endpoint remains `/field-work/whatsapp/webhook`: the existing exact-byte
HMAC-SHA256 check, verification challenge, configured database/company/phone ID,
256 KiB callback limit and delivery-status handling are reused. The addon overrides
only incoming message handling. While installed, it suppresses the legacy direct
lead creation even if `FIELD_WORK_WHATSAPP_INBOUND=1`; this is an intentional
rollout change requiring operator configuration before activation.

Meta is ACKed only after the signed event is durably committed. Disabled/unconfigured
sources return 503 for retry rather than silently dropping messages. n8n polls only
IDs through the scoped bearer API and invokes one processing request per ID; it
never receives Meta credentials or WhatsApp customer content. Three download attempts
maximum, then explicit operator retry. Repeated successful processing is a no-op.
Unsupported types remain visible errors and cannot be approved. No business creation
occurs at webhook receipt or n8n execution.

## Content and approval

- Text/captions and labelled Hebrew PDF/TXT/DOCX details are extracted locally.
- Original PDF/PNG/JPEG/WEBP/TXT/DOCX accepted; max three originals / 8 MiB total,
  PDFs max 20 pages, image pixel cap 16 million. Word macros, external relationships,
  embedded objects, encrypted/bomb archives and executable types are rejected.
- Scanned PDFs/images do not have OCR; their captions/phone/profile may suggest
  fields, with human completion. Free-form/ambiguous Hebrew is not claimed to be AI
  understanding. Profile names are suggestions, never trusted identity proof.
- Original source text is escaped into the work's existing audit chatter. Files are
  private attachments; originals are not registered as accounting PDFs and do not
  create debt. Existing work fields/financial history are never overwritten.
- Customer matching reuses normalized phone/email and existing operator permissions.
- Exact source+event is idempotent. Per-file hashes and normalized work identity
  detect cross-channel duplicates, including different service identities. Approval
  also checks a matched existing customer's completed intake across channels.
- Suspected duplicates cannot create another work. The reviewer can attach to the
  already approved original work. Existing-work attachment requires same company,
  active field work and matching customer contact; ambiguous matches require review.
- Different descriptions/addresses are not automatically merged; attachment or
  text similarity is not proof two real jobs are identical. Operator decision stays
  explicit, and no existing customer is silently overwritten.

## Cloud API configuration (future approved connection)

Keep the current Business app number untouched. Required evidence before connection:
Meta business portfolio and admin authority; existing Business app/phone eligibility;
Tech Provider or Solution Partner capable of **Embedded Signup v4 Coexistence**;
Meta app ID/secret, phone-number ID, configured system-user token with
`whatsapp_business_messaging`, subscription to message callbacks, HTTPS callback
and a separate verification secret. `whatsapp_business_management` is only needed
for approved setup/asset management, not granted to the Odoo intake service.

Meta documents Coexistence as keeping the same number and Business app. It is not
an automatic benefit of owning a Business app account. We have not checked this
account's eligibility or accepted onboarding terms, synchronized real chat history,
changed the number or installed a partner integration. Do not unregister the app or
use ordinary API migration as a substitute for Coexistence.

Odoo runtime env names (secrets never in Git):
- Existing `FIELD_WORK_DELIVERY_DB`, `FIELD_WORK_DELIVERY_COMPANY`,
  `FIELD_WORK_WHATSAPP_PHONE_ID`, `FIELD_WORK_WHATSAPP_APP_SECRET`,
  `FIELD_WORK_WHATSAPP_VERIFY_TOKEN`.
- `FIELD_AUTOMATION_TOKEN_PILOT_WHATSAPP` (32+ characters, n8n scoped bearer).
- `FIELD_AUTOMATION_META_TOKEN_PILOT_WHATSAPP` (Meta media token, Odoo only).
- `FIELD_AUTOMATION_META_VERSION` (explicit supported Graph version; no implicit fallback).
- Odoo source `pilot-whatsapp`, channel WhatsApp, exact configured phone ID,
  dedicated minimal service identity, disabled until connection acceptance.

Each media GET is bound to the configured phone ID; returned media URL is freshly
resolved, HTTPS/allowlisted, redirects and environment proxies disabled, byte/time
limits enforced, IDs/MIME/size/SHA-256 checked against both signed callback and Meta
metadata. No provider-supplied arbitrary URL is fetched. Expired media IDs require
operator recovery; Meta documents a 7-day availability for incoming media IDs and
5-minute URL expiry. Local tests replace only the Meta transport with synthetic
fixtures, never the webhook, n8n, extraction, approval or ORM business logic.

## Pricing and hosting gates

Official Meta pricing (checked 2026-12-05): incoming user-to-business messages have
no Meta messaging charge. This inbound-only MVP sends no messages/read receipts, so
expected outbound Meta messaging charge is $0. Hosting, partner onboarding/service
fees and future outbound templates are separate. Meta's current October 2026 policy
charges outbound service messages after the first 1,000 per number/month; do not
rely on older pages saying all service messages are free. Exact future Israel
outbound rates require the applicable category/rate card and volume, not a guessed
flat monthly price.

Cloady read-only billing checked 2026-12-05: current period $11.70, due $0, next
renewal $11.25 (2.5 vCPU / 5 GB / 6 GB). This is existing workspace spend, NOT n8n.
Prior template preview +$1.39/month is only indicative; the Git subdirectory wizard
incorrectly discovered root CRM Compose. Correct n8n Git discovery, immediate charge,
backup cost and safe spare capacity remain unverified. The official Cloady concepts
documentation supports `CLOADY_COMPOSEFILE_PATH=deploy/n8n/compose.yaml` (relative to
repository root), so a Git-based route is documented. A read-only draft preview on
the feature branch with that override still displayed root `compose.yaml`, Odoo +
PostgreSQL and $2.78/month, not n8n. That draft was cancelled; the displayed price
must not be quoted as an n8n offer. No deployment was attempted and no new service
was created. Correct build selection must be demonstrated before approving costs;
do not modify the CRM's root Compose or `cloady.json` to force it.
Git-versioned inactive workflows and candidate Docker/volume configuration remain in
`deploy/n8n`; no promise of deployability until those gates are verified.

On 2026-12-12, the template preview showed $1.39/month without backups and
$1.99/month with seven daily restore points. The workspace total remained $12.64
in both views. A folder URL was treated as a branch. No exact Git quote or immediate
charge was confirmed. The offline Compose contract checks only the n8n service,
port 5678, SQLite and named storage. Cloud persistence and redeploy remain untested.

## Security dependency follow-up

The 2026-12-12 npm production dependency comparison found 165 package-level
findings on 2.50.7 and 161 on 2.50.9 (32 critical, 74 high, 53 moderate, 2 low).
Four distinct critical root advisories concern fast-xml-parser, form-data, tar and
mongodb. The npm graph differs from the shipped pnpm image. Do not combine counts.
The previous CSV inventories are historical. No downgrade or blanket overrides.

The actual Linux amd64 Docker candidate was built from the pinned 2.50.9 index
and scanned by Trivy 0.77.0 in [CI](https://github.com/naor291291/odoo-pilot/actions/runs/48991758203).
[All 29 critical/high package-version results](n8n-image-review.csv) correspond
to one distinct critical and 22 distinct high IDs. CVE-2026-126837 affects MongoDB
drivers 6.11.0 and 6.21.0. Both lack the 7.8.0 fix. The SRV connection prerequisite
is absent from the two reviewed workflows: SQLite only, no MongoDB credential,
URI or allowed node. This scopes exposure for the current flows only. It does
not clear the installed drivers, future workflows, editor or compromised credentials.
The npm-free build and signed Alpine XML/TLS fixes reduced 67 occurrences to 29.
Image ID: `sha256:c8b20321cb0a97e74915dfb84855d8140031f5f71d1a33fd73970303429dfb3c`.
Reviewed 2.50.9 readers in github-archive.js and tar-package-reader.js and the
server.js diagnostics registration. Remaining High findings include archive tools, UI, Mongo and proxy
components. Review supported patched builds and rescan before production.
Do not replace internal pnpm packages or copy system libraries across distributions.
Public API, community packages and saving failed execution payloads are disabled.
Keep the editor private with MFA. The image inventory job produces evidence and
a warning on findings. A successful scan is not security approval.

## Verification

Results and CI links are recorded in PR #29. Tests cover both channels with synthetic
MIME/webhooks, real n8n HTTP processing, original PDF/image/DOCX, bad HMAC, replays,
cross-channel duplicate detection, customer reuse, new and existing work approval,
zero debt, scope/role checks, failed media retry, hash/URL mismatch and unsafe files.
Browser approval/screenshots run in CI; local Chromium cannot start due to missing
runtime libraries. Live Gmail OAuth, Meta onboarding/media and Cloady deployment are
explicitly not tested. PR #28 receives the existing accessible renderer on the today
agenda; its unchanged keyboard regression is rerun in full CRM CI.

## Future outbound (not enabled)

Reuse existing `field.work.delivery.attempt` and delivery provider/template logic,
never send from intake/AI. Require approved recipients, opt-in, authorized document,
explicit trigger, message idempotency, template/category/window checks and delivery
status audit. Confirmation messages, quotes, reminders and work updates remain OFF.

## Primary sources

- https://developers.facebook.com/documentation/business-messaging/whatsapp/embedded-signup/onboarding-business-app-users/
- https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing/
- https://developers.facebook.com/documentation/business-messaging/whatsapp/business-phone-numbers/media/
- https://developers.facebook.com/documentation/business-messaging/whatsapp/reference/media/media-api/

- https://cloady.com/docs/concepts (Compose selection, Git updates and resource billing)
