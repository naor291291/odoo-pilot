# Iris live business acceptance — 2026-11-28

Target: the existing Git-backed CRM; authenticated browser user Kobi. Initial live module 18.0.18.0.0; verified after PR #27 deployment: 18.0.18.0.1 (22f600f). Synthetic prefix `QA-IRIS-20261128`; jobs 10 and 11, customer 22, test contractor 23. No real accounting documents, customer messages, or changes to real business transactions. Test entries remain visibly marked and were not deleted.

This is live browser evidence, separate from CI. Result after patch regression: 13 PASS, 2 BLOCKED. No handover approval.

| # | Requirement | Expected | Observed | Result | Private evidence filename |
|---|---|---|---|---|---|
| 1 | הקמת עבודה בשני מסכים | לקוח, כתובת ותיאור ואז כרטיס מרכזי | נוצרו שתי עבודות בדיקה במסך הקמה ובכרטיס מרכזי בלבד | PASS | 01-setup.jpg |
| 2 | כרטיס עבודה מרכזי ועריכה לפי הרשאה | כל התחומים באותו מסך; שמירת הגנות כספיות | קובי ערך פרטים, סכום, הוצאות, שיבוץ ומסמכים. רענון שמר את הכרטיס המרכזי | PASS | 02-central-card.jpg |
| 3 | שם לקוח לפני שם העבודה בלוח | לקוח מודגש בשורה הראשונה | אומת בכרטיס הבדיקה המסונן | PASS | 03-customer-first.jpg |
| 4 | נוסחת עמלת קבלן | (700−273)×65%=277.55 ₪ | בסיס 427 ₪, עמלה 277.55 ₪; תרחיש שלילי חסם רישום תשלום | PASS | 04-commission-after-upgrade.jpg |
| 5 | החזר הוצאות קבלן | תוספת הוצאות מאושרות לעמלה בלבד | לפני אישור: 277.55 ₪; לאחר אישור 50 ₪: 327.55 ₪ | PASS | 05-reimbursement.jpg |
| 6 | חשבון עסקה וחשבונית מעדכנים גבייה | חוב נראה גם לפני אישור ביצוע | חשבון עסקה יצר חוב 700 ₪ בתור, ללא שיבוץ או תשלום; חשבונית נשמרה בחוב הקיים | PASS | 06-immediate-unpaid-queue.jpg |
| 7 | מניעת כפל חובות | חשבון עסקה וחשבונית לאותה עבודה יוצרים חוב אחד | שני מסמכים בסך 700 ₪ השאירו חוב 700 ₪ ולא 1,400 ₪ | PASS | 07-no-double-debt.jpg |
| 8 | תשלום חלקי | יתרת חוב מתעדכנת | תשלום מדומה 200 ₪ הותיר 500 ₪; מוצג שולם חלקית | PASS | 08-collection-queue.jpg |
| 9 | תשלום מלא ללא קבלה אינו סוגר | סגירה נחסמת גם לאחר אישור ביצוע ותשלום מלא | לאחר תקבולים מדומים 200+500 ₪ התקבלה שגיאת אימות שחובה לרשום קבלה | PASS | 09-close-without-receipt.jpg |
| 10 | תשלום מלא עם קבלה עובר לשולם | סגירה לאחר ביצוע מאושר, תשלום מלא וקבלה | הוספת קבלת בדיקה אפשרה מעבר לטופל ושולם; יתרה 0 ₪ | PASS | 10-12-paid-queue.jpg |
| 11 | היסטוריית מסמכים וקובצי PDF | שמירת מסמכים קודמים והורדתם | שלושת המסמכים נשמרו; PDF חשבון העסקה הורד וזהה למקור; לאחר השדרוג שמות הקבצים וקישורי ההורדה תקינים. הצעת מחיר נפתחה בדפדפן. | PASS | 11-history-after-upgrade.jpg |
| 12 | קיצור דרך לגבייה שהושלמה | רשימת עבודות ששולמו עם מסנן קבוע | העבודה הופיעה ברשימת שולם והוסרה מתור החובות הפתוחים | PASS | 12-paid-queue-after.jpg |
| 13 | קובי: כספים, אנשי קשר ופורטל מוגבל | Finance+Dispatcher ללא Administrator | נוצר איש קשר וחשבון פורטל סינתטי; קובי רשם מסמכים ותקבולים. קבוצות אומתו ללא system/erp_manager | PASS | 13-kobi-portal.jpg |
| 14 | רועי וירון: זהות וגישת פורטל מבודדת | שני קבלנים מזוהים עם כניסה והרשאות לעבודותיהם בלבד | רועי: כרטיס 11 ומשתמש פורטל פעיל 7 עם קבוצת קבלן. ירון: איש קשר 9 ללא משתמש. לא בוצעה כניסה כקבלן או בדיקת בידוד חיה | BLOCKED |  |
| 15 | עברית, RTL, מובייל ומסכים עסקיים | ממשק עברי תקין במחשב ובטלפון | תוקנו ואומתו כותרות עברית, שמות PDF, תפריט הגבייה והחיפוש. מחשב RTL עבר; בדיקה ברוחב CSS של 454px ללא גלילה חיצונית אינה תחליף לאימות מובייל 375/390px. | BLOCKED | 15-hebrew-formula-after.jpg |

## Identified defects and scope

PR #27 corrects duplicate finance navigation, English formula/audit labels, byte-count rendering of history PDFs, and generic search labels in paid collections. It also removes a fixed target version from the migration CI test and triggers that CI for addon changes. No business formula or ACL changes. Target 18.0.18.0.1; merged as 22f600f and deployed in the same Git application; all four interface fixes verified live as Kobi.

The prior nested-URL reload observation was retested: the central card survived refresh in this session. It is not treated as a reproduced defect requiring a speculative fix.

## Remaining live acceptance gates

- Roy has an active portal account and contractor group, verified read-only; actual contractor login and cross-contractor denial have not been exercised in the live browser.
- Yaron exists as partner 9 but has no linked user. A scoped customer-list search did not find him; read-only database lookup did. Do not infer absence from the filtered list, invent an email, or activate an unverified identity.
- Live 375/390px/mobile verification remains blocked: browser device emulation is organization-disabled, and no supported viewport setter is exposed. CI responsive tests are separate evidence.
- No mobile/cross-user readiness claim is made.
- The downloaded synthetic proforma matched the original SHA-256. The synthetic quote rendered in the live browser.
- Captured browser errors inspected were extension metadata errors; no blanket claim about every HTTP request is made.

Screenshots are private deliverables, not committed to GitHub.

## Verified patch deployment

- PR #27: all three CI workflows passed on 6f4c7c6; 262 Odoo tests, zero failures/errors; 18 supervisor unit tests passed, plus migration and browser suites.
- Stopped both existing services, preserved previous release reference, built main 22f600f, then started the same application. No resource or volume changes.
- Installed state 18.0.18.0.1 verified via read-only SQL. Private before/after proof: users (including password hashes), groups, 16 business tables, 60 attachment references and checksums unchanged. Backup count increased from 1 to 2 as expected.
- New paired local backup validated by startup; full restore of this new snapshot was not executed. Earlier restore/migration CI passed independently.
- Local HTTP 200; temporary public no-available-server response during startup cleared after readiness and one reload. Existing Kobi authenticated session resumed.
- Commission 277.55 and reimbursement total 327.55, three retained PDF filenames, paid queue, merged finance navigation and Hebrew labels verified after update.
- A 454px CSS viewport at browser zoom had no outer horizontal overflow; this is not 375/390px device verification.
