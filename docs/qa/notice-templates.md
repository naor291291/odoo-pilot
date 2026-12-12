# WhatsApp Utility · Hebrew · draft only

Submit each as a separate he utility template. Only {{1}} in the body. Use a synthetic PDF header sample for the last three.

| FIELD_WORK_WHATSAPP_*_TEMPLATE suffix | Suggested name | Body | Example |
|---|---|---|---|
| DISPATCH | bm_dispatch_he | שובצת לעבודה {{1}}. פרטי המועד והכתובת זמינים בפורטל המאובטח. | 456 |
| REVIEW | bm_review_he | דיווח ביצוע לעבודה {{1}} ממתין לבדיקתך במערכת. | 456 |
| TRAVEL | bm_travel_he | הטכנאי בדרך אליך עבור עבודה {{1}}. תודה, בראשית מקור המים. | 456 |
| INVOICE | bm_invoice_he | מצורפת חשבונית מס מספר {{1}}. | TEST-1 |
| RECEIPT | bm_receipt_he | מצורפת קבלה מספר {{1}}. | TEST-2 |
| INVOICE_RECEIPT | bm_invoice_receipt_he | מצורפת חשבונית מס קבלה מספר {{1}}. | TEST-3 |

Rules start absent (off). Configure one per event and company under אוטומציות. Require verified opted-in contacts. Enable the delivery cron only with separate approval, scoped DB/company, approved Meta templates, authenticated status callback, test-mode recipient allowlist and validated consent. Do not enable legacy automatic invoice delivery alongside manual billing without reviewing duplicate policy. A provider acknowledgement is not proof of delivery. Never retry unknown outcomes. Coexistence eligibility and business verification must be confirmed by Meta before onboarding the existing number. No outbound credential in n8n.
