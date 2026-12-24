"""English and Cantonese (written Hong Kong Cantonese, in Traditional Chinese).

The English sentence is the key, so code stays readable and a missing entry falls back to English.
"""
from contextvars import ContextVar
from datetime import date

LANGS = ("en", "yue")
_lang: ContextVar[str] = ContextVar("lang", default="en")


def use(lang: str | None) -> None:
    _lang.set(lang if lang in LANGS else "en")


def current() -> str:
    return _lang.get()


def tr(text: str, **values) -> str:
    if current() == "yue":
        text = YUE.get(text, text)
    return text.format(**values)


def short_date(d: date) -> str:
    return f"{d.month}月{d.day}日" if current() == "yue" else f"{d.day} {d:%b}"


def for_claude() -> str:
    """How Claude should write for this reader."""
    if current() == "yue":
        return ("Write to the traveller in natural Hong Kong Cantonese (廣東話口語, using words such as 係, 嘅, 唔, 喺, 咗), "
                "in Traditional Chinese characters. Not Mandarin phrasing.")
    return "Write to the traveller in English."


YUE = {
    # checklist
    "Passport valid for 6+ months after the return date": "護照有效期要過回程日之後至少6個月",
    "Entry rules and visa checked on the official site": "喺官方網站查清楚入境規定同簽證",
    "Travel insurance": "旅遊保險",
    "Mobile data (eSIM or roaming)": "上網數據（eSIM 或者漫遊）",
    "Online check-in": "網上辦理登機",
    "Bookings saved offline": "將訂單儲存落手機，冇網絡都睇到",
    # validation
    "use a big city in that time zone, such as Tokyo or London": "請輸入同一時區嘅大城市，例如東京或者 London",
    "use a city such as Osaka, or up to four 3-letter airport codes such as NRT,HND": "請輸入城市，例如大阪，或者最多4個機場代碼，例如 NRT,HND",
    "use a 3-letter currency code such as HKD": "請用3個字母嘅貨幣代碼，例如 HKD",
    "the trip ends before it starts": "旅程嘅結束日早過開始日",
    "an item with an end date needs a start date": "有結束日期嘅項目都要有開始日期",
    "the item ends before it starts": "項目嘅結束時間早過開始時間",
    "the return is before the departure": "回程早過出發日",
    # not found
    "That trip doesn't exist.": "搵唔到呢個旅程。",
    "That plan item doesn't exist.": "搵唔到呢個行程項目。",
    "That fare watch doesn't exist.": "搵唔到呢個機票監察。",
    "That checklist line doesn't exist.": "搵唔到呢個清單項目。",
    # spending
    "Me": "我",
    "That traveller doesn't exist.": "搵唔到呢位旅伴。",
    "That expense doesn't exist.": "搵唔到呢筆開支。",
    "There is already a traveller with that name.": "已經有同名嘅旅伴。",
    "You can't remove yourself.": "唔可以移除自己。",
    "{name} is part of an expense. Change or delete that expense first.": "有開支包括 {name}，請先修改或者刪除嗰筆開支。",
    "Enter the exchange rate from {a} to {b}.": "請輸入 {a} 兌 {b} 嘅匯率。",
    "The amount is too small.": "金額太細。",
    "This trip already has expenses added up in {cur}, so its currency can't change.": "呢個旅程已經有用 {cur} 計嘅開支，所以唔可以改貨幣。",
    "choose two different people for a transfer": "轉帳要揀兩個唔同嘅人",
    "choose who shares this": "請揀邊個一齊夾",
    "the amounts add up to {a}, not {b}": "各人金額加埋係 {a}，唔係 {b}",
    "That photo doesn't exist.": "搵唔到呢張相。",
    "That isn't a photo this app can open. Use a JPEG, PNG or WebP image.": "開唔到呢張相，請用 JPEG、PNG 或者 WebP 圖片。",
    "That photo is too large.": "張相太大。",
    "Claude couldn't find a receipt in this photo. Fill in the details yourself.": "Claude 喺相入面搵唔到收據，請自己填寫。",
    "The total couldn't be read.": "睇唔到總金額。",
    "The date couldn't be read.": "睇唔到日期。",
    "Only a PDF can be over 20 MB. Compress this file, or import only the itinerary part.": "只有 PDF 可以超過 20 MB。請壓縮呢個檔案，或者只匯入行程嗰部分。",
    "That PDF is over 20 MB and its pages are pictures, so there's no text to read. Import a screenshot of the itinerary pages instead.": "呢個 PDF 超過 20 MB，而且每頁都係圖片，冇文字可以讀。請改為匯入行程嗰幾頁嘅截圖。",
    # the spreadsheet and its copy in Drive
    "Trip": "旅程", "Destination": "目的地", "Starts": "開始", "Ends": "結束", "Ends on": "結束日期", "Time zone": "時區",
    "Currency": "貨幣", "Budget": "預算", "Planned costs in {cur}": "計劃開支（{cur}）", "Total spent": "總開支", "My share": "我嘅開支", "Notes": "備註",
    "The travel app replaces this sheet when the trip changes. Make changes in the app, not here.": "旅程一有改動，旅行管家就會更新呢份試算表。請喺應用程式改，唔好喺呢度改。",
    "Yes": "係", "No": "否", "Date": "日期", "Type": "類型", "What": "項目", "Place": "地點", "Cost": "費用", "Booked": "已訂",
    "Booking reference": "預訂編號", "Details": "詳情", "Category": "類別", "Amount": "金額", "Exchange rate": "匯率",
    "Value in {cur}": "折合 {cur}", "Paid by": "邊個俾錢", "Paid to": "俾咗邊個", "Receipt photo": "收據相片", "{name}'s share": "{name}嗰份",
    "Traveller": "旅伴", "Paid": "已付", "Share": "應付", "Balance": "結餘", "To settle up": "找數", "Pays": "俾錢俾",
    "Amount in {cur}": "金額（{cur}）", "Checklist": "清單", "Done": "完成", "Plan": "行程", "Spending": "開支", "Who owes whom": "邊個爭邊個錢",
    "From": "出發地", "To": "目的地", "Depart": "出發日期", "Return": "回程日期", "Adults": "成人", "Fare now": "而家票價", "Lowest seen": "見過最低價",
    "My target": "目標價", "Fares": "機票", "Flight": "機票", "Hotel": "酒店", "Transport": "交通", "Food": "飲食", "Activity": "活動", "Shopping": "購物",
    "Tax and fees": "稅項及費用", "Meeting": "會議", "Other": "其他", "Expense": "開支", "Income": "收入", "Transfer": "轉帳",
    "Travel agent": "旅行管家", "Google Drive didn't create the folder. Try again.": "Google Drive 開唔到資料夾，請再試。",
    "Google has disconnected": "Google 已經中斷連線",
    "These have stopped: {names}. Turn them on again in Settings. Fares are still being watched, and reminders still show in the app.": "以下功能已經停止：{names}。請喺設定重新開啟。機票監察會繼續，提示亦會照樣喺應用程式出現。",
    "Gmail reminders": "Gmail 提示", "saving to Google Drive": "儲存到 Google Drive", "Google Calendar": "Google 日曆",
    "importing from Google Drive": "由 Google Drive 匯入", "importing from Gmail": "由 Gmail 匯入",
    "This trip has no time zone, so times count as {zone} time. Add one under Edit trip.": "呢個旅程未有時區，所以時間會當係 {zone} 時間。請喺「編輯旅程」加返。",
    # the map
    "That isn't a Google My Maps link. It should contain google.com/maps/d/ and mid=.": "呢個唔係 Google「我的地圖」嘅連結。連結入面應該有 google.com/maps/d/ 同 mid=。",
    "Turn on place search first.": "請先開啟地點搜尋。",
    "OpenStreetMap is busy. Try again in a few minutes.": "OpenStreetMap 而家好忙，請過幾分鐘再試。", "Couldn't reach OpenStreetMap. Try again.": "連唔到 OpenStreetMap，請再試。",
    "That map file can't be read. Export it again from My Maps as KML or KMZ.": "讀唔到呢個地圖檔案。請喺「我的地圖」再匯出做 KML 或者 KMZ。",
    "That file only links to the map. Export it from My Maps again with “Keep data up to date” switched off.": "呢個檔案只係連去地圖嘅連結。請喺「我的地圖」再匯出，唔好剔「保持資料最新」。",
    "Google doesn't let apps read a My Maps map from Drive. In My Maps, open the map's menu, choose “Export to KML/KMZ”, and import that file.": "Google 唔俾程式直接由雲端硬碟讀「我的地圖」。請喺「我的地圖」打開個地圖嘅選單，揀「匯出為 KML/KMZ」，再匯入嗰個檔案。",
    "There are no pins in that map.": "呢個地圖冇任何地點。", "Pin": "地點", "Time": "時間", "Latitude": "緯度", "Longitude": "經度",
    # plan checks
    ", ": "、",
    "“{b}” starts before “{a}” ends on {day}.": "{day} 撞時間：「{a}」未完，「{b}」就開始。",
    "“{title}” is on {day}, outside the trip dates.": "「{title}」喺 {day}，唔喺旅程日期之內。",
    "No place to stay for the night of {days}.": "{days} 晚未有地方住。",
    "Nothing planned on {days}.": "{days} 未有安排。",
    "{a} to {b}": "{a}至{b}",
    "{n} days to go and not marked as booked: {items}.": "仲有 {n} 日出發，但未標示為已訂：{items}。",
    "{n} days to go and not marked as booked: {items} and {more} more.": "仲有 {n} 日出發，但未標示為已訂：{items}，另外仲有 {more} 項。",
    "{n} item(s) with no date yet.": "有 {n} 個項目未有日期。",
    "Planned costs are {amount} over budget.": "計劃開支超出預算 {amount}。",
    "Not counted in the total: {amounts}. Costs in other currencies aren't converted.": "未計入總數：{amounts}。其他貨幣嘅開支唔會自動兌換。",
    # Google
    "Google didn't accept the sign-in. Try again.": "Google 唔接受今次登入，請再試。",
    "Google didn't return your profile. Try again.": "Google 冇傳返你嘅帳戶資料，請再試。",
    "Connect this Google feature in Settings first.": "請先喺設定度開啟呢項 Google 功能。",
    "The saved Google connection can't be read. Reconnect it in Settings.": "讀唔到之前儲存嘅 Google 連接，請喺設定度重新連接。",
    "Google ended the connection. Reconnect it in Settings.": "Google 已經中斷連接，請喺設定度重新連接。",
    "Google sign-in is not answering. Try again in a few minutes.": "Google 登入暫時冇回應，請過幾分鐘再試。",
    "Couldn't reach Google. Try again.": "連唔到 Google，請再試。",
    "Google refused the request: {reason}": "Google 拒絕咗呢個要求：{reason}",
    "Booking reference: {ref}": "訂單編號：{ref}",
    "Trip: {title}": "旅程：{title}",
    "(no subject)": "（冇標題）",
    "That isn't a Gmail message.": "呢個唔係 Gmail 郵件。",
    "That email has no readable text.": "呢封電郵冇可以讀取嘅文字。",
    "Changed {day}": "{day} 更新",
    "That isn't a Drive file.": "呢個唔係 Google 雲端硬碟檔案。",
    "“{name}” is over 80 MB. Compress it, or upload only the itinerary pages.": "「{name}」超過 80 MB，請壓縮檔案，或者只上載行程嗰幾頁。",
    # fares
    "No fare source is set up. Add SERPAPI_KEY to the app's settings (Environment on Render).": "未設定機票資料來源，請喺程式設定（Render 嘅 Environment）加入 SERPAPI_KEY。",
    "This month's limit of {n} fare lookups is used up.": "今個月 {n} 次機票查詢已經用晒。",
    "Couldn't reach the fare service.": "連唔到機票資料服務。",
    "SerpApi didn't accept SERPAPI_KEY.": "SerpApi 唔接受你嘅 SERPAPI_KEY。",
    "SerpApi's own search limit is used up.": "SerpApi 帳戶嘅查詢次數已經用晒。",
    "The fare service answered with status {status}.": "機票資料服務出錯（狀態 {status}）。",
    "The fare service said: {message}": "機票資料服務回覆：{message}",
    "No fares were found for these dates. Airlines often open sales about 11 months ahead.": "呢啲日期搵唔到機票。航空公司通常出發前大約11個月先開賣。",
    "The departure date has passed.": "出發日期已經過咗。",
    "Now {amount} below what you paid.": "而家比你俾嘅價錢平 {amount}。",
    "Now {amount} above what you paid.": "而家比你俾嘅價錢貴 {amount}。",
    "At or below your target.": "已經去到或者低過你嘅目標價。",
    "Below the usual range for this route.": "低過呢條航線平時嘅價錢。",
    "Within 2% of the lowest fare on record.": "同紀錄最低價相差唔夠 2%。",
    "Three weeks or less to go, when fares more often rise than fall.": "仲有三星期或者更少就出發，呢段時間通常加價多過減價。",
    "Above the usual range, with time to wait.": "貴過平時，但仲有時間等。",
    "Around its usual price.": "同平時價錢差唔多。",
    # alerts
    "The fare is {amount} less than you paid. Check your ticket's change and refund rules before you rebook.": "而家機票比你俾嘅平 {amount}。重新訂票之前，記得睇清楚原有機票嘅更改同退票規則。",
    "The fare has reached your target of {amount}.": "機票已經去到你嘅目標價 {amount}。",
    "This is the lowest fare on record, down from {amount}.": "呢個係紀錄以嚟最低價，之前最低係 {amount}。",
    "The fare has dropped below the usual range for this route.": "機票跌穿咗呢條航線平時嘅價錢範圍。",
    "The fare rose {percent} since the last check, from {amount}.": "機票比上次查嗰陣貴咗 {percent}，之前係 {amount}。",
    "[Simulated] ": "【模擬】",
    "Open the app: {url}": "打開應用程式：{url}",
    "direct": "直航", "stops: {n}": "轉機 {n} 次", "back {day}": "{day} 回程", "one way": "單程", "total for {n} adults": "{n} 位成人總數",
    "See the flights: {url}": "睇航班：{url}", "Test from your travel app": "旅行管家測試電郵",
    "Gmail reminders are working. Did your phone show a notification for this email? If not, open the Gmail app's notification settings and choose all new mail.": "Gmail 提示運作正常。手機有冇為呢封電郵彈出通知？如果冇，請打開 Gmail 應用程式嘅通知設定，揀「所有新郵件」。",
    "{o} to {d}, {day}": "{o} 去 {d}，{day}",
    "{price} on {site}: {route}": "{site} 有 {price}：{route}",
    "Price is per adult.": "價錢係每位成人計。",
    "The page doesn't say whether your dates are included.": "網頁冇講明包唔包你嘅日期。",
    "Confirm the price and conditions on the site.": "請去返網站確認價錢同條款。",
    "To fix:": "要處理：",
    "Still on your checklist:": "清單上面仲未做：",
    "{title} starts today": "{title} 今日出發",
    "{title} starts tomorrow": "{title} 聽日出發",
    "{title} starts in {n} days": "{title} 仲有 {n} 日出發",
    "Everything is ticked off. Have a good trip.": "全部搞掂晒，旅途愉快！",
    "Add ANTHROPIC_API_KEY to scan Hong Kong sites.": "加入 ANTHROPIC_API_KEY 就可以搜尋香港網站。",
    "This month's limit of {n} site scans is used up.": "今個月 {n} 次網站搜尋已經用晒。",
    "Check the fare at least once first.": "請先查一次機票價錢。",
    # Claude
    "Add ANTHROPIC_API_KEY to the app's settings (Environment on Render) to use the AI features.": "請喺程式設定（Render 嘅 Environment）加入 ANTHROPIC_API_KEY，先可以用 AI 功能。",
    "Claude didn't accept ANTHROPIC_API_KEY.": "Claude 唔接受你嘅 ANTHROPIC_API_KEY。",
    "Claude is busy. Try again in a minute.": "Claude 而家好忙，請過一分鐘再試。",
    "Claude returned an error: {message}": "Claude 出錯：{message}",
    "Couldn't reach Claude.": "連唔到 Claude。",
    "Claude's answer couldn't be read. Try again.": "讀唔到 Claude 嘅回覆，請再試。",
    "The document is too long to read in one go. Split it and import each part.": "文件太長，一次過讀唔晒。請分開幾部分匯入。",
    "Claude declined to read this.": "Claude 拒絕處理呢份內容。",
    "“.{ext}” files can't be read. Use PDF, Word (.docx), Excel (.xlsx), an image or text.": "讀唔到「.{ext}」檔案。請用 PDF、Word（.docx）、Excel（.xlsx）、圖片或者文字檔。",
    "That file is damaged or password-protected.": "檔案損壞咗，或者有密碼保護。",
    "That file has no text in it.": "檔案入面冇文字。",
    "That file is too long. Import only the itinerary part.": "檔案太長，請只匯入行程部分。",
    "Imported trip": "匯入嘅旅程",
    "A field": "其中一欄",
    "{title}: “{value}” wasn't usable, so it was left out": "{title}：「{value}」用唔到，所以冇放入去",
    "{n} rows couldn't be read": "有 {n} 行讀唔到",
    "This chat has reached its spending limit. Start a new chat to go on.": "呢段對話已經去到使費上限。刪除對話再開過，就可以繼續。",
    "Claude had a problem and stopped. Send your message again.": "Claude 出咗問題停咗，請再傳送一次。",
    "Claude declined to answer that.": "Claude 拒絕回答呢個問題。",
    "That took too long. Send your message again.": "等得太耐，請再傳送一次。",
    "Something went wrong in the app. Send your message again.": "應用程式出錯，請再傳送一次。",
    "Wait for the current reply first.": "請等埋而家呢個回覆先。",
    "The chat wasn't deleted. {why}": "對話未刪除到。{why}",
    # web
    "Sign in first.": "請先登入。",
    "Google features need a real Google sign-in.": "Google 功能要用真正嘅 Google 帳戶登入先用到。",
    "That file is over 80 MB. Compress it, or import only the itinerary pages.": "檔案超過 80 MB，請壓縮檔案，或者只匯入行程嗰幾頁。",
}
