# Travel agent 旅行管家

A personal travel agent that you sign in to with Google. It keeps the plan for each trip, watches airfares from Hong Kong, and tells you when to book. Every screen is available in English and 廣東話.

> **廣東話簡介：** 用 Google 帳戶登入，將你每個旅程嘅行程放埋一齊，AI 幫你留意香港出發嘅機票同香港網站優惠，啱價就通知你，仲會幫你計開支、夾錢同找數。右上角可以隨時轉語言，提示、電郵同 Claude 嘅回覆都會跟住轉。

## What it does

- **Trips.** Import a plan from a PDF, Word or Excel file, screenshot, pasted text, Google Drive or a booking email. You check the result before it's saved.
- **Plan checks.** Points out time clashes, nights without a hotel, empty days, unbooked items and overspending.
- **Trip map.** Shown on the trip's own page, above the plan, and larger with more tools under **Map**. Every place in the plan is a pin, with an icon and colour for flights, hotels, transport, sights and food. Tap a pin for the date, time, type and details, or for directions in Google Maps. Show one day with its route, hide types from the legend, search for a place and add it to the plan, or tap the map to put a pin where you want it. You can also paste the link to your own Google My Maps map to show it with the trip, or move pins to and from My Maps as a file.
- **Live fares.** Looks up fares in the Hong Kong edition of Google Flights, in HKD, every 12 hours.
- **Hong Kong sites.** Claude searches airline, agency and deal sites such as Cathay Pacific, HK Express, Trip.com HK, Wing On Travel and hutchgo every 48 hours.
- **Alerts.** Fare hits your target, new low, below the usual range, rising fast, or cheaper than you paid. Also reminders 14 and 3 days before a trip. They always show in the app. For each fare you choose whether they also come by Gmail, once you turn on Gmail reminders in Settings. If an email fails, the app keeps trying for a day.
- **Spending.** Record who paid for what, split it equally, by shares or by exact amounts, and see your share, the total and who owes whom. Handles refunds, transfers and other currencies, with totals by category and day.
- **Receipt photos.** Take a photo of a receipt in any language. Claude fills in the shop, amount, currency, date and category; you check it and save. The photo stays with the expense. You can also add a photo to an expense you saved earlier; its details stay as they are.
- **Assistant.** Ask about your trips, spending and fares in either language, or tell it "I paid ¥3,000 for lunch, split with Alex". It can change plans and fare watches and add expenses. It can't book, pay, delete or email.
- **Copy in your Google Drive.** Turn it on once, and each trip gets its own folder with a Google Sheet (plan, spending, who owes whom, checklist, fares) and the receipt photos, updated within a minute of a change. You can also download a trip as an Excel file.
- **On every device.** A website on a laptop or desktop, and an app on an iPhone or iPad: in Safari, tap Share, then **Add to Home Screen**. It then opens full screen with its own icon and tab bar.
- **Calendar.** Add a trip to Google Calendar, or download an `.ics` file.

[How it compares with other travel apps, and what could come next](docs/app-review.md)

## Try it first (no accounts or keys)

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
DEMO_MODE=1 uvicorn app.main:app
```

Open http://localhost:8000. Fares are made up, and Google and Claude features are off. Needs Python 3.13.

## Set it up for real

Copy `.env.example` to `.env`, then fill it in.

### 1. Google sign-in

Sign in to the [Google Auth Platform](https://console.cloud.google.com/auth/overview) with the Google account you'll use in the app.

1. Press **Get started** and choose the **Personal** audience if only you will use the app. Personal apps have no "unverified app" warning and no 7-day expiry, but only the account that created the app can sign in, and the choice can't be changed later.
2. Create an OAuth client of type **Web application**. Under authorized redirect URIs add `http://localhost:8000/auth/callback` (or `https://your-address/auth/callback`). It must match exactly.
3. Copy the client ID and secret into `.env` straight away: the secret is shown only once. Put your Google address in `ALLOWED_EMAILS`. Nobody else can sign in.
4. In the same project, enable the [Calendar](https://console.cloud.google.com/apis/library/calendar-json.googleapis.com), [Gmail](https://console.cloud.google.com/apis/library/gmail.googleapis.com) and [Drive](https://console.cloud.google.com/apis/library/drive.googleapis.com) APIs. Plain sign-in works without them.

If Personal isn't offered, or several people will sign in, choose **External** and then press **Publish app** under Audience. While it's "Testing", Google ends Calendar, Gmail and Drive connections after 7 days. Once published, Google shows an "unverified app" warning because this is your own private app; choose Advanced to continue.

A school or work Google account may block apps like this one. If so, use a personal account.

Signing in only shares your name and email. Each of these is off until you turn it on in Settings:

| Feature | Google permission |
|---|---|
| Gmail reminders | Send mail (the app only sends to yourself) |
| Save to Google Drive | Create files, and see only the files this app made |
| Google Calendar | View and edit events |
| Import from Google Drive | Read files |
| Gmail booking emails | Read mail |

### 2. Live fares

Create a key at [SerpApi](https://serpapi.com/) and set `SERPAPI_KEY`. The app stops at 250 lookups a month by default, and checks less often as you add more fare watches.

### 3. Claude

Create a key in the [Claude Console](https://platform.claude.com/) and set `ANTHROPIC_API_KEY`. Usage is billed to you. The limits are 40 site scans a month and US$2 per assistant chat; change them in `.env`. The default Claude model needs an account with 30-day data retention.

### 4. Run it

```sh
docker compose up -d --build
```

Fares are only checked while the app is running, so use a computer or server that stays on. To reach it from your phone, put it behind an HTTPS address, and change `BASE_URL` and the redirect URI to match. Keep it to one process: the monitor runs inside it.

### Or host it on Render, for use from your phone

[`render.yaml`](render.yaml) describes the server and its storage. It costs about US$7.25 a month (check [Render's prices](https://render.com/pricing)); Claude and SerpApi are billed separately.

1. In the [Render dashboard](https://dashboard.render.com/), choose **New > Blueprint**, connect this repository and pick `main`.
2. Fill in the values it asks for: your Google address, the Google client ID and secret, and the SerpApi and Claude keys. For either of the last two, you can type `later` and add the real key afterwards under **Environment**.
3. When it's running, copy its address, such as `https://travel-agent-xxxx.onrender.com`. In your Google client, add that address followed by `/auth/callback` as another redirect URI.
4. On a laptop or desktop, open the address and sign in. On an iPhone or iPad, open it in Safari, tap Share, then **Add to Home Screen**, and sign in from the new icon: it keeps its own sign-in, separate from Safari.

When a change reaches `main` and passes its checks on GitHub, Render restarts the app with it. Trips and receipts are kept. If you use your own domain, set `BASE_URL` to it and add its redirect URI too.

## Good to know

- The site scan finds offers on pages that search engines have indexed. It isn't a live price check, so confirm on the site. Only links from the listed sites are shown.
- Fares come from Google Flights through SerpApi, so an airline that doesn't sell there won't show up.
- Reminders in the app show while it's open, or when you next open it. For a notification on your phone while the app is closed, use Gmail reminders and press **Send a test** in Settings to check that your phone shows them.
- The Drive copy goes one way. The app replaces the sheet when the trip changes, so make changes in the app. Chats, alerts and settings aren't copied.
- Deleting an expense also moves its photo to the Drive bin. Deleting a whole trip leaves its Drive folder alone.
- PDFs can be up to 80 MB, other files up to 20 MB. From a PDF over 20 MB only the text is read, not the pictures.
- The map finds places from their names, one a second, the first time you open it with place search turned on. The full name works best, in English or the local language. If a pin is wrong, open it and press **Move pin**. Anything it can't find is listed under the map for you to place.
- To show your own Google map with a trip, first share it in My Maps so that anyone with the link can view it. Anyone who has that link can then see it. The link must contain `google.com/maps/d/`; short links don't work, so open one first and copy the address.
- From a Google My Maps file, only pins come across, not lines, shapes or photos. Google gives apps no direct way to read the pins, so it works with a file: in My Maps, open the map's menu and choose **Export to KML/KMZ**. If offered, leave out the "keep data up to date" option, because that file holds only a link.
- Type a city such as Tokyo or 大阪 for a time zone or airport. For less common places, use an airport code.
- Expenses in another currency use the exchange rate you type in; the app remembers the last one for that trip. Planned costs in other currencies aren't converted.
- Travellers you add for splitting costs are just names. They don't get an account or see the trip.

## Privacy

- Trips, expenses, fares and chats are kept in a SQLite file in `data/`. The Google connection is stored encrypted with `SECRET_KEY`. Neither belongs in git, and `.gitignore` leaves them out.
- Receipt photos are shrunk in your browser, which also removes hidden location details, and are kept in the same SQLite file. Only you can open them.
- Documents you import, receipt photos, fare details, and what you tell the assistant are sent to Anthropic. The assistant runs on Claude Managed Agents, a beta service that keeps the chat until you press Delete chat.
- Routes and dates are sent to SerpApi.
- Place search on the map is off until you turn it on. Then, when you open a trip's map, its place names are sent to OpenStreetMap to find them, without your name or your account. Items with no place send their title, if they're a hotel or an activity. With Claude switched on, the names it can't find go to Anthropic too. Your browser loads the map pictures straight from OpenStreetMap. A My Maps map you choose to show comes straight from Google.
- If you turn on saving to Drive, trips, expenses and receipt photos are copied to the Drive of the account you sign in with. Anyone you share that folder with can see them.

## Map service rules

The map uses OpenStreetMap's free public servers, which are run on donations. Finding places by name is off until you choose to turn it on, because you, as the person running the app, are responsible for how it is used. Read their [place search policy](https://operations.osmfoundation.org/policies/nominatim/) first, and the [map picture policy](https://operations.osmfoundation.org/policies/tiles/) before you change how the map works. The app is built to stay within them for one household:

- At most one place search a second for the whole app, never while you type, and every answer is kept so it isn't asked again.
- The app names itself in each search, and the credit to OpenStreetMap stays on the map.
- They can change the rules or stop the service at any time. To switch to another one, change `GEOCODE_URL` or `TILE_URL`; no new code is needed.
- No bulk searches, and no downloading maps for offline use.

If many people will use your copy, set `GEOCODE_URL` and `TILE_URL` to a provider made for that.

## Development

### One side branch for each function

`main` is the app. Each function has a side branch, and its code reaches the app when that branch is merged into `main`.

| Function | Side branch | Server (`app/`) | Screens (`app/static/`) | Tests |
|---|---|---|---|---|
| Shared base: start-up, database, security, page frame, automatic checks | `feature/app-base` | `main.py`, `web.py`, `db.py`, `models.py`, `config.py` | `app.js`, `core.js`, `style.css` | `test_app.py` |
| English and 廣東話 | `feature/cantonese` | `i18n.py`, `routes/language.py` | `language.js`, `language-picker.js`, `yue.js` | `test_language.py` |
| Reminders in the app and by Gmail | `feature/reminders` | `routes/reminders.py`, `monitor.py` (when to send) | `reminders.js` | `test_reminders.py` |
| Google sign-in and permissions, settings | `feature/google-account` | `google.py`, `routes/account.py` | `settings.js` | `test_account.py` |
| AI fare monitor, Hong Kong sites | `feature/fare-monitor` | `monitor.py`, `flights.py`, `routes/fares.py`, `ai.py` (scan, advice) | `fares.js` | `test_fares.py` |
| Trip plans, checks, checklist, calendar | `feature/trip-plans` | `trips.py`, `places.py`, `calendar_file.py`, `routes/trips.py` | `trips.js` | `test_trips.py` |
| App on iPhone and iPad, website on computers | `feature/home-screen-app` | | `device.js`, `manifest.webmanifest`, icons | `test_home_screen.py` |
| Trip map, Google My Maps files | `feature/trip-map` | `maps.py`, `routes/maps.py`, `ai.py` (place names) | `map.js`, `leaflet/` | `test_maps.py` |
| Importing a plan | `feature/plan-import` | `routes/importing.py`, `ai.py` (reading plans) | `importing.js` | `test_importing.py` |
| Trip spending and receipt photos | `feature/spending` | `spending.py`, `routes/spending.py`, `ai.py` (reading receipts) | `spending.js` | `test_spending.py` |
| Assistant | `feature/assistant` | `agent.py`, `routes/assistant.py` | `assistant.js` | `test_assistant.py` |
| Copy in Google Drive, Excel download | `feature/drive-copy` | `drive_copy.py`, `workbook.py`, `routes/drive.py` | `drive.js` | `test_drive.py` |

To change a function, or add one:

```sh
git switch main && git pull
git switch feature/spending && git merge main   # or, for a new function: git switch -c feature/its-name
# change the code, run the checks below, commit
git push -u origin HEAD
git switch main && git merge --no-ff feature/spending && git push
```

GitHub runs the checks on every push, to every branch (`.github/workflows/checks.yml`).

### Checks

```sh
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest        # tests
ruff check .            # likely mistakes in the server
npx eslint@10.17.0 .    # likely mistakes in the screens
```

The tests use fake Google, SerpApi and Claude responses. To change the wording, edit `app/i18n.py` (alerts, warnings, errors) or `app/static/yue.js` (screens). A test fails if a sentence has no Cantonese.
