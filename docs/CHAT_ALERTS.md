# Alerts in Telegram / WhatsApp

The autopilot (app/services/autopilot.py) messages the user's own chat app when something matters, and the chat can
talk back to the analyst. Code: `app/services/notify_chat.py`, `app/api/notify.py`, UI `frontend/src/app/components/ChatAlerts.tsx`.

## What the user sees
- In the app: bell popover or Protect → Notifications → **Alerts in Telegram / WhatsApp** → Connect. On a phone the
  chat opens directly; on desktop a QR code is shown. Tapping Start (Telegram) or sending the prefilled
  `START <code>` (WhatsApp) links the chat. The dialog notices within 2 s.
- In the chat:
  - Alerts: protection that is priced and ready, a level being crossed (auto or the user's own rules) and the weekly
    check-up. "Now watching" items stay in the app.
  - Several alerts from one autopilot run arrive as one message. The same event is sent at most once per 20 h, with
    at most 40 messages per chat a day.
  - Telegram alerts come with the market image and a Review / Open button (button only on a public https origin).
- Commands: `/status` (value, bad case now and with the plan, first steps), `/alerts`, `/help`, `/stop` (or `STOP`).
  Anything else goes to the same analyst as the in-app chat.
- A watcher runs the autopilot for linked sessions every 15 min (`CHAT_WATCH_MINUTES`), so alerts arrive with the app
  closed.

## Telegram setup (2 minutes, works on localhost)
1. In Telegram, message @BotFather → `/newbot` → pick a name and a username ending in `bot`.
2. Put the token in the root `.env`: `TELEGRAM_BOT_TOKEN=123456:ABC...` and restart the backend.
3. On startup the backend reads the bot's username, sets the command menu and starts long polling. With a public
   https `PUBLIC_BASE_URL` it registers a webhook instead (`/api/notify/telegram/webhook`, secret-token checked).
   `TELEGRAM_POLLING=true` forces polling.

## WhatsApp setup (Meta Cloud API, needs a public URL)
1. developers.facebook.com → create an app → add WhatsApp. Use the test number or add your own.
2. `.env`: `WHATSAPP_TOKEN` (a permanent system-user token), `WHATSAPP_PHONE_ID` (API setup page), `WHATSAPP_NUMBER`
   (the same number, e.g. `+15551234567`), `WHATSAPP_APP_SECRET` (App settings → Basic), `WHATSAPP_VERIFY_TOKEN`
   (any string).
3. Webhook: callback URL `<PUBLIC_BASE_URL>/api/notify/whatsapp/webhook`, verify token as above, subscribe to
   `messages`. Inbound payloads are rejected unless their `X-Hub-Signature-256` matches the app secret.
4. For alerts more than 24 h after the user last wrote, WhatsApp only allows templates: create a Utility template
   (e.g. `sidereon_alert`, body `{{1}}` newline `{{2}}` newline `Details are in Sidereon.`) and set `WHATSAPP_TEMPLATE`.
   Without it, alerts outside the window are held back (logged), never errors.

## Privacy and safety
- A chat is linked only by a single-use code (8 characters, 15 min) that the session itself asked for. One chat
  belongs to one session, and one chat per channel per session.
- Copy is informational ("protection is priced and waiting for your review"); nothing is ever traded from the chat.
