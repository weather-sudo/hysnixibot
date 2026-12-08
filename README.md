# Stream Bot

ربات تلگرام برای بستن خودکار گروه هنگام استریم.

## Deploy روی Railway

1. ریپو رو به Railway وصل کن
2. Start Command: `python bot.py`
3. Volume اضافه کن با mount path: `/data`
4. متغیرها رو توی تب Variables ست کن (ببین `.env.example`)

## دستورات ادمین

- `/status` — وضعیت ورکر
- `/check` — چک دستی
- `/test` — تست بستن گروه
- `/close` — بستن دستی
- `/open` — باز کردن دستی

## گرفتن file_id عکس

عکس رو توی چت خصوصی ربات بفرست، خودش file_id می‌ده.