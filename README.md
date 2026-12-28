# PS5 Amazon India Gift Card Monitor

בוט אוטומטי שרץ בחינם ב-**GitHub Actions** כל **30 דקות** ומנטר דיווחים בזמן אמת על חזרה למלאי של כרטיסי PlayStation / PS5 Gift Card באמזון הודו (`amazon.in`).

## איך זה עובד?
1. כל 30 דקות מופעל ה-Workflow [`.github/workflows/monitor.yml`](.github/workflows/monitor.yml).
2. הסקריפט [`monitor.py`](monitor.py) בודק פידים פומביים של קהילות גיימינג הודיות (`r/ps5india`, `r/IndianGaming` דרך RSS ו-Arctic Shift API, וכן Google News India RSS) ללא עקיפת מנגנוני CAPTCHA.
3. אם נמצא דיווח טרי (מה-6 שעות האחרונות) על חזרה למלאי באמזון הודו — הבוט פותח אוטומטית **GitHub Issue** עם תווית `restock-alert` ומתייג אותך, כך שתקבל התראה למייל / אפליקציית GitHub (עם מניעת כפילויות אוטומטית).

## איך מפעילים בדיקה ידנית או משנים תדירות?
- **בדיקה ידנית:** לשונית **Actions** -> **Check PS5 Gift Card Restocks (Amazon India)** -> **Run workflow**.
- **כיבוי/השהיה:** לשונית **Actions** -> בחירת ה-Workflow -> תפריט `...` -> **Disable workflow**.
- **קבלת התראות למייל:** ודא שבחלק העליון של הריפו לחוץ **Watch -> All Activity** (או Participating and @mentions — מופעל כברירת מחדל כי הבוט מתייג אותך ב-Issue).
