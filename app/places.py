"""Turns a city people type, in English or Chinese, into its time zone and airports."""
import re
from functools import lru_cache
from zoneinfo import available_timezones

_TABLE = """
Asia/Hong_Kong | HKG | hong kong, 香港
Asia/Macau | MFM | macau, macao, 澳門
Asia/Taipei | TPE,TSA | taipei, 台北, 臺北
Asia/Taipei | KHH | kaohsiung, 高雄
Asia/Taipei | RMQ | taichung, 台中, 臺中
Asia/Taipei | TNN | tainan, 台南, 臺南
Asia/Tokyo | NRT,HND | tokyo, 東京, 东京
Asia/Tokyo | KIX | osaka, kyoto, nara, 大阪, 京都, 奈良
Asia/Tokyo | UKB | kobe, 神戶
Asia/Tokyo | NGO | nagoya, 名古屋
Asia/Tokyo | CTS | sapporo, hokkaido, 札幌, 北海道
Asia/Tokyo | HKD | hakodate, 函館
Asia/Tokyo | FUK | fukuoka, 福岡
Asia/Tokyo | KMJ | kumamoto, 熊本
Asia/Tokyo | KOJ | kagoshima, 鹿兒島
Asia/Tokyo | OKA | okinawa, naha, 沖繩, 那霸
Asia/Tokyo | ISG | ishigaki, 石垣
Asia/Tokyo | SDJ | sendai, 仙台
Asia/Tokyo | HIJ | hiroshima, 廣島
Asia/Tokyo | TAK | takamatsu, 高松
Asia/Seoul | ICN,GMP | seoul, 首爾, 首尔
Asia/Seoul | PUS | busan, 釜山
Asia/Seoul | CJU | jeju, 濟州
Asia/Shanghai | PEK,PKX | beijing, 北京
Asia/Shanghai | PVG,SHA | shanghai, 上海
Asia/Shanghai | CAN | guangzhou, 廣州, 广州
Asia/Shanghai | SZX | shenzhen, 深圳
Asia/Shanghai | TFU,CTU | chengdu, 成都
Asia/Shanghai | CKG | chongqing, 重慶
Asia/Shanghai | XIY | xi'an, xian, 西安
Asia/Shanghai | HGH | hangzhou, 杭州
Asia/Shanghai | HRB | harbin, 哈爾濱
Asia/Shanghai | KMG | kunming, 昆明
Asia/Shanghai | SYX | sanya, 三亞
Asia/Urumqi | URC | urumqi, 烏魯木齊
Asia/Bangkok | BKK,DMK | bangkok, 曼谷
Asia/Bangkok | HKT | phuket, 布吉, 普吉
Asia/Bangkok | CNX | chiang mai, 清邁
Asia/Bangkok | USM | koh samui, 蘇梅
Asia/Singapore | SIN | singapore, 新加坡
Asia/Kuala_Lumpur | KUL | kuala lumpur, 吉隆坡
Asia/Kuala_Lumpur | PEN | penang, 檳城
Asia/Kuching | BKI | kota kinabalu, sabah, 沙巴, 亞庇
Asia/Manila | MNL | manila, 馬尼拉
Asia/Manila | CEB | cebu, 宿霧
Asia/Ho_Chi_Minh | SGN | ho chi minh, saigon, 胡志明
Asia/Ho_Chi_Minh | HAN | hanoi, 河內
Asia/Ho_Chi_Minh | DAD | da nang, danang, 峴港
Asia/Ho_Chi_Minh | CXR | nha trang, 芽莊
Asia/Phnom_Penh | SAI | siem reap, angkor, 暹粒, 吳哥
Asia/Makassar | DPS | bali, denpasar, 峇里
Asia/Jakarta | CGK | jakarta, 雅加達
Asia/Kolkata | DEL | delhi, 德里
Asia/Kathmandu | KTM | kathmandu, nepal, 加德滿都, 尼泊爾
Indian/Maldives | MLE | maldives, male, 馬爾代夫
Asia/Dubai | DXB | dubai, 杜拜
Europe/Istanbul | IST | istanbul, 伊斯坦堡
Africa/Cairo | CAI | cairo, egypt, 開羅, 埃及
Africa/Nairobi | NBO | nairobi, kenya, 內羅畢, 肯雅
Africa/Johannesburg | CPT | cape town, 開普敦
Europe/London | LHR,LGW | london, 倫敦
Europe/London | MAN | manchester, 曼徹斯特
Europe/London | EDI | edinburgh, 愛丁堡
Europe/Paris | CDG,ORY | paris, 巴黎
Europe/Rome | FCO | rome, 羅馬
Europe/Rome | MXP | milan, 米蘭
Europe/Madrid | MAD | madrid, 馬德里
Europe/Madrid | BCN | barcelona, 巴塞隆拿
Europe/Amsterdam | AMS | amsterdam, 阿姆斯特丹
Europe/Berlin | FRA | frankfurt, 法蘭克福
Europe/Berlin | MUC | munich, 慕尼黑
Europe/Zurich | ZRH | zurich, switzerland, 蘇黎世, 瑞士
Europe/Vienna | VIE | vienna, 維也納
Europe/Prague | PRG | prague, 布拉格
Europe/Helsinki | HEL | helsinki, 赫爾辛基
Atlantic/Reykjavik | KEF | reykjavik, iceland, 冰島
Australia/Sydney | SYD | sydney, 悉尼
Australia/Melbourne | MEL | melbourne, 墨爾本
Australia/Brisbane | BNE | brisbane, 布里斯本
Australia/Perth | PER | perth, 珀斯
Pacific/Auckland | AKL | auckland, new zealand, 奧克蘭, 新西蘭
America/Los_Angeles | LAX | los angeles, 洛杉磯
America/Los_Angeles | SFO | san francisco, 三藩市
America/New_York | JFK,EWR | new york, 紐約
America/New_York | BOS | boston, 波士頓
America/Vancouver | YVR | vancouver, 溫哥華
America/Toronto | YYZ | toronto, 多倫多
"""
CITIES = [(name.strip(), zone.strip(), codes.strip())
          for zone, codes, names in (row.split("|") for row in _TABLE.strip().splitlines())
          for name in names.split(",")]
# A whole country only settles the time zone.
COUNTRIES = {"japan": "Asia/Tokyo", "日本": "Asia/Tokyo", "korea": "Asia/Seoul", "韓國": "Asia/Seoul",
             "taiwan": "Asia/Taipei", "台灣": "Asia/Taipei", "臺灣": "Asia/Taipei", "china": "Asia/Shanghai",
             "thailand": "Asia/Bangkok", "泰國": "Asia/Bangkok", "vietnam": "Asia/Ho_Chi_Minh", "越南": "Asia/Ho_Chi_Minh",
             "france": "Europe/Paris", "法國": "Europe/Paris", "italy": "Europe/Rome", "意大利": "Europe/Rome",
             "germany": "Europe/Berlin", "德國": "Europe/Berlin", "england": "Europe/London", "英國": "Europe/London"}


def _in(name: str, text: str) -> bool:
    """Chinese names have no spaces around them; English ones must be whole words, so Male isn't found in "female"."""
    return bool(re.search(rf"\b{re.escape(name)}\b", text)) if name.isascii() else name in text


@lru_cache
def _zones() -> dict[str, str]:
    names = sorted(available_timezones(), key=lambda z: ("/" not in z, z))
    out = {z.lower(): z for z in names}
    for z in names:
        if z.split("/")[0] in ("Africa", "America", "Asia", "Atlantic", "Australia", "Europe", "Indian", "Pacific"):
            out.setdefault(z.rsplit("/", 1)[-1].lower(), z)
    return out


def zone(text: str) -> str | None:
    """A time zone from its proper name, a city, or a destination such as "Osaka and Kyoto, Japan"."""
    text = text.strip().lower()
    if text in COUNTRIES:
        return COUNTRIES[text]
    exact = _zones().get(text.replace(" ", "_"))
    if exact:
        return exact
    # A trip through several zones has no single answer, so it's left for the traveller to say.
    found = {z for name, z, _ in CITIES if _in(name, text)} or {z for name, z in COUNTRIES.items() if _in(name, text)}
    return found.pop() if len(found) == 1 else None


def airports(text: str) -> str | None:
    text = text.strip().lower()
    return next((codes for name, _, codes in CITIES if name == text), None)


def airports_in(text: str) -> str | None:
    """Airports of the first city named in a trip's destination."""
    text = text.lower()
    spots = [(m, codes) for name, _, codes in CITIES if _in(name, text) and (m := text.find(name)) >= 0]
    return min(spots)[1] if spots else None
