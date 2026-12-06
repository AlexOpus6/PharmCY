import io
import json
import math
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
ONCALL_FILE = DATA_DIR / "pharmacies.json"
SEED_FILE = DATA_DIR / "cyprus_pharmacies_seed.json"
OVERRIDES_FILE = DATA_DIR / "manual_overrides.json"
OUT_FILE = DATA_DIR / "all_pharmacies.json"
CACHE_FILE = DATA_DIR / "geocode_cache.json"
OSM_CACHE_FILE = DATA_DIR / "osm_pharmacies_cache.json"
REPORT_FILE = DATA_DIR / "address_report.txt"

GOV_PAGE_URL = "https://www.gov.cy/moh-phs/documents/diimereyonta-farmakeia/"
ARCGIS_URL = "https://geocode.arcgis.com/arcgis/rest/services/World/GeocodeServer/findAddressCandidates"
ARCGIS_MAX_QUERIES_PER_RUN = 350

DISTRICT_CENTERS = {
    "Λευκωσία": (35.1667, 33.3667),
    "Λεμεσός": (34.6851, 33.0442),
    "Λάρνακα": (34.9220, 33.6233),
    "Πάφος": (34.7768, 32.4245),
    "Αμμόχωστος": (35.0390, 33.9810),
}

MUNI_TO_DISTRICT = [
    # Λεμεσός
    ("λεμεσ", "Λεμεσός"), ("limassol", "Λεμεσός"),
    ("μεσα γειτον", "Λεμεσός"), ("γερμασογ", "Λεμεσός"), ("πολεμιδ", "Λεμεσός"),
    ("αγιος αθανασ", "Λεμεσός"), ("υψων", "Λεμεσός"), ("κολοσσ", "Λεμεσός"),
    ("επισκοπ", "Λεμεσός"), ("παρεκκλησ", "Λεμεσός"), ("τραχων", "Λεμεσός"),
    ("παραμυθ", "Λεμεσός"), ("παλωδει", "Λεμεσός"), ("μονιατ", "Λεμεσός"),
    ("αγιος τυχων", "Λεμεσός"), ("χαλκουτσ", "Λεμεσός"), ("αγιος νικολα", "Λεμεσός"),
    ("καψαλ", "Λεμεσός"), ("νεαπολ", "Λεμεσός"), ("ζακακ", "Λεμεσός"),
    ("μουτταγιακ", "Λεμεσός"), ("ερυμ", "Λεμεσός"), ("ερημ", "Λεμεσός"),
    ("σουν", "Λεμεσός"), ("φασουλ", "Λεμεσός"), ("μον", "Λεμεσός"),
    ("σπιταλ", "Λεμεσός"), ("απεσι", "Λεμεσός"), ("μαθηκωλ", "Λεμεσός"),
    ("πισσουρ", "Λεμεσός"), ("κυπερουντ", "Λεμεσός"), ("τριμικλιν", "Λεμεσός"),
    ("αγρ", "Λεμεσός"), ("πελενδρ", "Λεμεσός"), ("πλατρ", "Λεμεσός"),

    # Λευκωσία
    ("λευκωσι", "Λευκωσία"), ("nicosia", "Λευκωσία"),
    ("στροβολ", "Λευκωσία"), ("εγκωμ", "Λευκωσία"), ("λακαταμ", "Λευκωσία"),
    ("αγλαντζ", "Λευκωσία"), ("δαλ", "Λευκωσία"), ("αγιος δομετι", "Λευκωσία"),
    ("λατσι", "Λευκωσία"), ("τσερ", "Λευκωσία"), ("λυμπ", "Λευκωσία"),
    ("γερι", "Λευκωσία"), ("κακοπετρι", "Λευκωσία"), ("παλαιοχωρ", "Λευκωσία"),
    ("κατω πυργ", "Λευκωσία"), ("αστρομαριτ", "Λευκωσία"), ("πανω δευτερ", "Λευκωσία"),
    ("κατω δευτερ", "Λευκωσία"), ("περα χωρ", "Λευκωσία"), ("παλλουριωτισσ", "Λευκωσία"),
    ("αγιοι ομολογητ", "Λευκωσία"), ("ανθουπολ", "Λευκωσία"), ("αγιος ανδρε", "Λευκωσία"),
    ("καιμακλ", "Λευκωσία"), ("καϊμακλ", "Λευκωσία"), ("λυθροδοντ", "Λευκωσία"),
    ("ψημολοφ", "Λευκωσία"), ("ακακ", "Λευκωσία"), ("περιστερων", "Λευκωσία"),
    ("αγιοι τριμιθ", "Λευκωσία"), ("ευρυχ", "Λευκωσία"), ("μαλουντ", "Λευκωσία"),
    ("παλαιομετοχ", "Λευκωσία"), ("αναγει", "Λευκωσία"), ("αγια βαρβαρ", "Λευκωσία"),
    ("κληρ", "Λευκωσία"), ("μοσφιλωτ", "Λευκωσία"), ("αρεδι", "Λευκωσία"),
    ("κοκκινοτριμιθ", "Λευκωσία"),

    # Λάρνακα
    ("λαρνακ", "Λάρνακα"), ("larnaca", "Λάρνακα"),
    ("αραδιππ", "Λάρνακα"), ("οροκλιν", "Λάρνακα"), ("λιβαδ", "Λάρνακα"),
    ("λειβαδ", "Λάρνακα"), ("αθηαιν", "Λάρνακα"), ("λευκαρ", "Λάρνακα"),
    ("κιτι", "Λάρνακα"), ("δρομολαξ", "Λάρνακα"), ("ξυλοφαγ", "Λάρνακα"),
    ("μενε", "Λάρνακα"), ("ψευδ", "Λάρνακα"), ("αλεθρικ", "Λάρνακα"),
    ("τρουλλ", "Λάρνακα"), ("κοφιν", "Λάρνακα"), ("ξυλοτυμπ", "Λάρνακα"),
    ("ορμηδει", "Λάρνακα"), ("χοιροκοιτι", "Λάρνακα"), ("αγγλισιδ", "Λάρνακα"),
    ("καλο χωρ", "Λάρνακα"), ("σκαριν", "Λάρνακα"), ("περβολι", "Λάρνακα"),
    ("κορν", "Λάρνακα"), ("πυλ", "Λάρνακα"),

    # Πάφος
    ("παφ", "Πάφος"), ("paphos", "Πάφος"), ("pafos", "Πάφος"),
    ("γεροσκηπ", "Πάφος"), ("χρυσοχ", "Πάφος"), ("χλωρακ", "Πάφος"),
    ("πεγει", "Πάφος"), ("πολις", "Πάφος"), ("εμπα", "Πάφος"),
    ("κισσονεργ", "Πάφος"), ("προδρομ", "Πάφος"), ("κονι", "Πάφος"),
    ("αναβαργ", "Πάφος"), ("πολεμ", "Πάφος"), ("μεσογ", "Πάφος"),
    ("τρεμιθουσ", "Πάφος"), ("κουκλι", "Πάφος"), ("τιμ", "Πάφος"),

    # Αμμόχωστος
    ("αμμοχωστ", "Αμμόχωστος"), ("famagusta", "Αμμόχωστος"),
    ("παραλιμν", "Αμμόχωστος"), ("σωτηρ", "Αμμόχωστος"), ("φρεναρ", "Αμμόχωστος"),
    ("δερυν", "Αμμόχωστος"), ("αγια ναπ", "Αμμόχωστος"), ("λιοπετρ", "Αμμόχωστος"),
    ("αυγορ", "Αμμόχωστος"), ("αχν", "Αμμόχωστος"), ("βρυσουλ", "Αμμόχωστος"),
]

MUNI_AREA_RULES: dict[str, tuple[tuple[float, float], float]] = {
    "λεμεσ": ((34.6851, 33.0442), 16.0),
    "μεσα γειτον": ((34.7000, 33.0480), 6.5),
    "αγιος αθανασ": ((34.7130, 33.0580), 7.5),
    "γερμασογ": ((34.7000, 33.0830), 7.5),
    "πολεμιδ": ((34.6960, 33.0050), 7.5),
    "υψων": ((34.6880, 32.9630), 8.5),
    "κολοσσ": ((34.6810, 32.9360), 7.5),
    "επισκοπ": ((34.6710, 32.8990), 7.5),
    "παρεκκλησ": ((34.7250, 33.1530), 8.5),
    "τραχων": ((34.6750, 32.9760), 6.5),
    "παραμυθ": ((34.7490, 32.9870), 7.5),
    "παλωδει": ((34.7340, 32.9960), 7.5),
    "μονιατ": ((34.8670, 32.8960), 7.5),
    "αγιος τυχων": ((34.7160, 33.1400), 7.5),
    "μουτταγιακ": ((34.7210, 33.1030), 6.5),
    "ερυμ": ((34.6810, 32.9170), 6.5),
    "ερημ": ((34.6810, 32.9170), 6.5),
    "σουν": ((34.7350, 32.8800), 7.5),
    "φασουλ": ((34.7560, 33.0480), 7.5),
    "μον": ((34.7390, 33.1970), 7.5),
    "πισσουρ": ((34.6690, 32.7010), 8.5),
    "κυπερουντ": ((34.9390, 32.9730), 8.5),
    "τριμικλιν": ((34.8530, 32.9120), 8.5),
    "αγρ": ((34.9180, 33.0160), 8.5),

    "λευκωσι": ((35.1667, 33.3667), 16.0),
    "στροβολ": ((35.1480, 33.3420), 8.5),
    "εγκωμ": ((35.1610, 33.3140), 7.5),
    "λακαταμ": ((35.1180, 33.3070), 8.5),
    "αγλαντζ": ((35.1510, 33.3950), 7.5),
    "δαλ": ((35.0250, 33.4220), 8.5),
    "αγιος δομετι": ((35.1740, 33.3370), 6.5),
    "λατσι": ((35.1050, 33.3820), 7.5),
    "τσερ": ((35.0750, 33.3180), 6.5),
    "γερι": ((35.1060, 33.4180), 7.5),
    "λυμπ": ((34.9980, 33.4620), 7.5),
    "λυθροδοντ": ((34.9520, 33.2970), 7.5),
    "κληρ": ((35.0200, 33.1780), 7.5),
    "αρεδι": ((35.0480, 33.1960), 7.5),
    "μοσφιλωτ": ((34.9530, 33.4250), 7.5),
    "ευρυχ": ((35.0070, 32.9020), 7.5),

    "λαρνακ": ((34.9220, 33.6233), 16.0),
    "αραδιππ": ((34.9520, 33.5910), 7.5),
    "οροκλιν": ((34.9780, 33.6550), 6.5),
    "λιβαδ": ((34.9510, 33.6270), 6.5),
    "λειβαδ": ((34.9510, 33.6270), 6.5),
    "κιτι": ((34.8470, 33.5730), 6.5),
    "δρομολαξ": ((34.8770, 33.5880), 6.5),
    "μενε": ((34.8610, 33.5950), 6.5),
    "ψευδ": ((34.9470, 33.4620), 7.5),
    "τρουλλ": ((35.0320, 33.6150), 7.5),
    "κοφιν": ((34.8240, 33.3910), 7.5),
    "ξυλοτυμπ": ((35.0170, 33.7420), 7.5),
    "ορμηδει": ((34.9920, 33.7770), 7.5),
    "χοιροκοιτι": ((34.7970, 33.3360), 7.5),
    "αγγλισιδ": ((34.8550, 33.4560), 7.5),
    "καλο χωρ": ((34.9280, 33.5370), 7.5),
    "περβολι": ((34.8280, 33.5810), 7.5),
    "κορν": ((34.9230, 33.3970), 7.5),
    "πυλ": ((35.0120, 33.6910), 7.5),
    "ξυλοφαγ": ((34.9770, 33.8490), 7.5),

    "παφ": ((34.7768, 32.4245), 16.0),
    "γεροσκηπ": ((34.7610, 32.4530), 6.5),
    "χλωρακ": ((34.7980, 32.4110), 6.5),
    "πεγει": ((34.8830, 32.3820), 7.5),
    "πολις": ((35.0350, 32.4250), 7.5),
    "κισσονεργ": ((34.8230, 32.4010), 6.5),
    "κονι": ((34.7850, 32.4590), 6.5),
    "μεσογ": ((34.8150, 32.4550), 6.5),
    "πολεμ": ((34.8860, 32.5090), 7.5),

    "παραλιμν": ((35.0390, 33.9810), 14.0),
    "σωτηρ": ((35.0270, 33.9520), 6.5),
    "φρεναρ": ((35.0420, 33.9230), 6.5),
    "δερυν": ((35.0650, 33.9610), 6.5),
    "αγια ναπ": ((34.9820, 34.0010), 7.5),
    "λιοπετρ": ((35.0080, 33.8920), 6.5),
}

CY_TZ = timezone(timedelta(hours=2))
try:
    from zoneinfo import ZoneInfo
    NICOSIA_TZ = ZoneInfo("Asia/Nicosia")
except Exception:
    NICOSIA_TZ = CY_TZ


def norm_text(s: str) -> str:
    if not s:
        return ""
    s = str(s).lower().strip()
    replacements = {
        "ά": "α", "έ": "ε", "ή": "η", "ί": "ι", "ό": "ο", "ύ": "υ", "ώ": "ω",
        "ϊ": "ι", "ΐ": "ι", "ϋ": "υ", "ΰ": "υ"
    }
    return "".join(replacements.get(ch, ch) for ch in s)


def clean_card_hint(raw: str | None) -> str:
    if raw is None:
        return ""
    s = re.sub(r"\s+", " ", str(raw).replace("\n", " ")).strip()
    if not s or s.lower() in {"0", "0.0", "none", "null", "nan", "-"}:
        return ""
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return ""
    return s


def encode_url_safe(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    encoded_path = urllib.parse.quote(urllib.parse.unquote(parsed.path), safe="/%")
    encoded_query = urllib.parse.quote(urllib.parse.unquote(parsed.query), safe="=&%")
    return urllib.parse.urlunparse((parsed.scheme, parsed.netloc, encoded_path, parsed.params, encoded_query, parsed.fragment))


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return r * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def infer_district(lat: float | None, lon: float | None, raw_district: str = "", raw_muni: str = "") -> str:
    m_norm = norm_text(raw_muni)
    for key, val in MUNI_TO_DISTRICT:
        if key in m_norm:
            return val

    d_norm = norm_text(raw_district)
    for key, val in [
        ("λευκωσι", "Λευκωσία"), ("nicosia", "Λευκωσία"),
        ("λεμεσ", "Λεμεσός"), ("limassol", "Λεμεσός"),
        ("λαρνακ", "Λάρνακα"), ("larnaca", "Λάρνακα"),
        ("παφ", "Πάφος"), ("paphos", "Πάφος"), ("pafos", "Πάφος"),
        ("αμμοχωστ", "Αμμόχωστος"), ("famagusta", "Αμμόχωστος"), ("παραλιμν", "Αμμόχωστος"),
    ]:
        if key in d_norm:
            return val

    if lat is not None and lon is not None:
        return min(DISTRICT_CENTERS.items(), key=lambda item: haversine_km(lat, lon, item[1][0], item[1][1]))[0]

    return "Λευκωσία"


def is_in_cyprus(lat: float, lon: float) -> bool:
    return 34.55 <= lat <= 35.75 and 32.25 <= lon <= 34.65


def within_expected_area(lat: float, lon: float, district: str, muni: str) -> tuple[bool, str]:
    if not is_in_cyprus(lat, lon):
        return False, "outside_cyprus"

    mn = norm_text(muni)
    for key, ((m_lat, m_lon), max_km) in MUNI_AREA_RULES.items():
        if key in mn:
            dist_km = haversine_km(lat, lon, m_lat, m_lon)
            if dist_km > max_km:
                return False, f"far_from_muni({key}:{dist_km:.1f}km)"
            return True, "ok"

    d_center = DISTRICT_CENTERS.get(district)
    if d_center:
        dist_km = haversine_km(lat, lon, d_center[0], d_center[1])
        if dist_km > 40.0:
            return False, f"far_from_district({district}:{dist_km:.1f}km)"
    return True, "ok"


def fetch_bytes(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 20) -> bytes:
    safe_url = encode_url_safe(url)
    req_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "*/*",
        "Accept-Language": "el-GR,el;q=0.9,en;q=0.8",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(safe_url, data=data, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def parse_xlsx_rows(raw_bytes: bytes) -> list[list[str]]:
    rows: list[list[str]] = []
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall(".//{http://schemas.openxmlformats.org/spreadsheetml/2006/main}si"):
                texts = [t.text or "" for t in si.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")]
                shared_strings.append("".join(texts))

        sheet_names = [n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")]
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        for sheet_name in sheet_names:
            s_root = ET.fromstring(zf.read(sheet_name))
            for r in s_root.findall(".//m:sheetData/m:row", ns):
                vals: list[str] = []
                for c in r.findall("m:c", ns):
                    t = c.attrib.get("t", "")
                    v_el = c.find("m:v", ns)
                    is_el = c.find("m:is", ns)
                    val = ""
                    if t == "s" and v_el is not None and v_el.text is not None:
                        idx = int(v_el.text)
                        val = shared_strings[idx] if idx < len(shared_strings) else ""
                    elif t == "inlineStr" and is_el is not None:
                        val = "".join(x.text or "" for x in is_el.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"))
                    elif v_el is not None and v_el.text is not None:
                        val = v_el.text
                    vals.append(val.strip())
                if any(vals):
                    rows.append(vals)
    return rows


def parse_xls_biff_rows(raw_bytes: bytes) -> list[list[str]]:
    try:
        import xlrd  # type: ignore
        wb = xlrd.open_workbook(file_contents=raw_bytes)
        rows: list[list[str]] = []
        for sh in wb.sheets():
            for r_idx in range(sh.nrows):
                vals = [str(sh.cell_value(r_idx, c_idx)).strip() for c_idx in range(sh.ncols)]
                if any(vals):
                    rows.append(vals)
        return rows
    except Exception:
        return []


def parse_html_table_rows(raw_bytes: bytes) -> list[list[str]]:
    text = ""
    for enc in ("utf-8", "cp1253", "iso-8859-7", "latin1"):
        try:
            text = raw_bytes.decode(enc)
            break
        except Exception:
            continue
    if not text:
        return []

    rows: list[list[str]] = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", text, flags=re.S | re.I):
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)
        cleaned = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in cells]
        if any(cleaned):
            rows.append(cleaned)
    return rows


def parse_spreadsheet_bytes(raw: bytes, url: str) -> list[list[str]]:
    if raw[:2] == b"PK":
        return parse_xlsx_rows(raw)
    if url.lower().endswith(".xls"):
        biff_rows = parse_xls_biff_rows(raw)
        if biff_rows:
            return biff_rows
    return parse_html_table_rows(raw)


def normalize_phone(raw: str) -> str:
    m = re.search(r"(?:\+?357\s*)?(?:2\d|9\d|7\d)[\s\-]?\d{5,6}", raw or "")
    if not m:
        return ""
    digits = re.sub(r"\D", "", m.group(0))
    if digits.startswith("357") and len(digits) == 11:
        return "+" + digits
    if len(digits) == 8:
        return "+357" + digits
    return ""


def phone_last8(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    return digits[-8:] if len(digits) >= 8 else ""


def detect_column_map(rows: list[list[str]]) -> dict[str, int]:
    col_map: dict[str, int] = {}
    for r in rows[:15]:
        for idx, cell in enumerate(r):
            cn = norm_text(cell)
            if "επαρχια" in cn and "district" not in col_map:
                col_map["district"] = idx
            elif ("επιθετ" in cn or "surname" in cn) and "surname" not in col_map:
                col_map["surname"] = idx
            elif ("ονομα" in cn and "επιθετ" not in cn) and "firstname" not in col_map:
                col_map["firstname"] = idx
            elif ("φαρμακει" in cn and "τηλεφων" not in cn) and "name" not in col_map:
                col_map["name"] = idx
            elif ("συμπληρωματικ" in cn) and "address_extra" not in col_map:
                col_map["address_extra"] = idx
            elif ("διευθυνσ" in cn or "οδος" in cn) and "address" not in col_map:
                col_map["address"] = idx
            elif ("κοινοτητα" in cn or "δημος" in cn or "περιοχ" in cn) and "muni" not in col_map:
                col_map["muni"] = idx
            elif ("τηλεφων" in cn and ("φαρμακει" in cn or "1" in cn)) and "pharm_phone" not in col_map:
                col_map["pharm_phone"] = idx
            elif ("τηλεφων" in cn and ("οικι" in cn or "σπιτ" in cn or "home" in cn)) and "home_phone" not in col_map:
                col_map["home_phone"] = idx
            elif ("τηλεφων" in cn or "tel" in cn) and "pharm_phone" not in col_map:
                col_map["pharm_phone"] = idx
        if len(col_map) >= 4:
            break
    return col_map


def is_garbage_row(name: str, address: str, muni: str, pharm_phone: str, home_phone: str) -> bool:
    clean_name = norm_text(name).replace("φαρμακειο", "").strip()
    if not clean_name or len(clean_name) < 2:
        return True
    if re.fullmatch(r"[\d\s\.\-\/]+", clean_name):
        return True
    if not address and not muni and not pharm_phone and not home_phone:
        return True
    return False


def extract_pharmacies_from_rows(rows: list[list[str]], fallback_district: str = "", is_private_list: bool = False) -> list[dict]:
    found: list[dict] = []
    col_map = detect_column_map(rows)

    for r in rows:
        non_empty = [c for c in r if c and c.strip() and c.strip() != "0"]
        if len(non_empty) < 2:
            continue

        joined_norm = norm_text(" ".join(non_empty))
        if any(kw in joined_norm for kw in ["ημερομηνια", "ημερα", "επιθετο", "συμπληρωματικη διευθυνση", "τηλεφωνο φαρμακειου", "τηλεφωνο οικιας", "καταλογος ιδιωτικων"]):
            continue

        def get_col(key: str) -> str:
            idx = col_map.get(key)
            if idx is not None and idx < len(r):
                return re.sub(r"\s+", " ", r[idx] or "").strip()
            return ""

        surname = get_col("surname")
        firstname = get_col("firstname")
        full_person = " ".join(part for part in [surname, firstname] if part).strip()
        raw_name = get_col("name") or full_person

        address = get_col("address")
        address_extra = clean_card_hint(get_col("address_extra"))
        muni = get_col("muni")
        raw_dist = get_col("district")
        pharm_phone = normalize_phone(get_col("pharm_phone"))
        home_phone = normalize_phone(get_col("home_phone"))

        if not raw_name or not address or not muni:
            phones_found: list[str] = []
            text_cells: list[str] = []
            for cell in non_empty:
                c_clean = re.sub(r"\s+", " ", cell).strip()
                p = normalize_phone(c_clean)
                if p:
                    phones_found.append(p)
                    continue
                if re.match(r"^\d{1,2}[/-]\d{1,2}[/-]\d{2,4}$|^\d{4}-\d{2}-\d{2}$", c_clean):
                    continue
                if norm_text(c_clean) in {"δευτερα", "τριτη", "τεταρτη", "πεμπτη", "παρασκευη", "σαββατο", "κυριακη", "αμ", "πμ", "μμ"}:
                    continue
                if re.match(r"^\d+(?:\.\d+)?$", c_clean):
                    continue
                text_cells.append(c_clean)

            if not pharm_phone and phones_found:
                pharm_phone = phones_found[0]
            if not home_phone and len(phones_found) > 1:
                home_phone = phones_found[1]

            if not raw_name and len(text_cells) >= 2:
                raw_name = f"{text_cells[0]} {text_cells[1]}".strip()
                text_cells = text_cells[2:]
            elif not raw_name and text_cells:
                raw_name = text_cells[0]
                text_cells = text_cells[1:]

            if not address and text_cells:
                address = text_cells[0]
                text_cells = text_cells[1:]
            if not address_extra and len(text_cells) >= 2:
                address_extra = clean_card_hint(text_cells[0])
                text_cells = text_cells[1:]
            if not muni and text_cells:
                muni = text_cells[-1]

        if is_garbage_row(raw_name, address, muni, pharm_phone, home_phone):
            continue

        if not norm_text(raw_name).startswith("φαρμακει"):
            display_name = f"Φαρμακείο {raw_name}"
        else:
            display_name = raw_name

        district = infer_district(None, None, fallback_district or raw_dist, muni)

        found.append({
            "name": display_name,
            "address": re.sub(r"\s+", " ", (address or "").replace("\n", " ")).strip(),
            "address_extra": address_extra,
            "municipality": muni,
            "district": district,
            "pharmacy_phone": pharm_phone,
            "home_phone": home_phone,
            "lat": None,
            "lng": None,
            "coord_source": None,
            "source": "gov_private" if is_private_list else "gov_oncall_list"
        })
    return found


def fetch_gov_spreadsheets() -> list[dict]:
    items: list[dict] = []
    try:
        html = fetch_bytes(GOV_PAGE_URL, timeout=15).decode("utf-8", errors="ignore")
    except Exception as exc:
        print(f"[warn] Could not load gov.cy page: {exc}", flush=True)
        return items

    links = re.findall(r'href=["\']([^"\']+\.(?:xlsx|xls))["\']', html, flags=re.I)
    unique_urls: list[str] = []
    for href in links:
        full_url = urllib.parse.urljoin(GOV_PAGE_URL, href)
        if full_url not in unique_urls:
            unique_urls.append(full_url)

    print(f"[info] Found {len(unique_urls)} spreadsheet links on gov.cy", flush=True)
    for url in unique_urls:
        decoded_name = urllib.parse.unquote(url).split("/")[-1]
        is_private = ("ιδιωτικ" in norm_text(decoded_name)) or ("private" in norm_text(decoded_name))
        hint_district = "" if is_private else infer_district(None, None, decoded_name, "")
        try:
            raw = fetch_bytes(url, timeout=20)
            rows = parse_spreadsheet_bytes(raw, url)
            extracted = extract_pharmacies_from_rows(rows, fallback_district=hint_district, is_private_list=is_private)
            print(f"[info] {decoded_name} -> {len(extracted)} rows (raw rows: {len(rows)})", flush=True)
            items.extend(extracted)
        except Exception as exc:
            print(f"[warn] Failed parsing {decoded_name}: {exc}", flush=True)

    return items


def load_cache() -> dict:
    if CACHE_FILE.exists():
        try:
            return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_cache(cache: dict) -> None:
    CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


def clean_address_for_geocode(addr: str) -> str:
    s = (addr or "").replace("\n", " ").strip()
    s = re.split(
        r",?\s*(?:κατ\.?|καταστημα|shop|apt\.?|building|μεγαρο|πολυκατοικια|παρα\s+την|πλησιον|απεναντι)",
        s,
        maxsplit=1,
        flags=re.I,
    )[0]
    s = re.sub(r"\s+", " ", s).strip(" ,")
    return s


def candidate_queries_for_item(item: dict) -> list[tuple[str, str]]:
    """Επιστρέφει ζεύγη (raw_query, normalized_key) για cache & δωρεάν ArcGIS."""
    district = (item.get("district") or "").strip()
    clean_addr = clean_address_for_geocode(item.get("address") or "")
    muni = (item.get("municipality") or "").strip()
    pairs: list[tuple[str, str]] = []
    seen_keys: set[str] = set()

    if clean_addr:
        parts1 = [p for p in [clean_addr, muni, district, "Cyprus"] if p]
        q1 = ", ".join(parts1)
        k1 = norm_text(q1)
        if k1 not in seen_keys:
            pairs.append((q1, k1))
            seen_keys.add(k1)

        street_only = re.sub(r"\b\d+[α-ωa-zA-Z]?\b", "", clean_addr)
        street_only = re.sub(r"\s+", " ", street_only).strip(" ,")
        if street_only and len(street_only) >= 3 and street_only != clean_addr:
            parts2 = [p for p in [street_only, muni, district, "Cyprus"] if p]
            q2 = ", ".join(parts2)
            k2 = norm_text(q2)
            if k2 not in seen_keys:
                pairs.append((q2, k2))
                seen_keys.add(k2)
    return pairs


def apply_cached_coords(items: list[dict], cache: dict) -> list[dict]:
    applied = 0
    skipped = 0

    for item in items:
        district = (item.get("district") or "").strip()
        muni = (item.get("municipality") or "").strip()
        matched = None
        source_label = None

        for _, q_key in candidate_queries_for_item(item):
            for prefix, src in [("google:", "google_exact"), ("arcgis:", "arcgis")]:
                entry = cache.get(prefix + q_key)
                if isinstance(entry, dict) and entry.get("lat") is not None and entry.get("lng") is not None:
                    lat_f, lon_f = float(entry["lat"]), float(entry["lng"])
                    ok_area, _ = within_expected_area(lat_f, lon_f, district, muni)
                    if ok_area:
                        matched = {"lat": round(lat_f, 6), "lng": round(lon_f, 6)}
                        source_label = src
                        break
                    else:
                        skipped += 1
            if matched:
                break

        if matched:
            item["lat"], item["lng"] = matched["lat"], matched["lng"]
            item["coord_source"] = source_label
            applied += 1
        else:
            item["lat"] = None
            item["lng"] = None
            item["coord_source"] = None

    print(f"[info] Cache lookup: applied {applied} valid coordinates, skipped {skipped} outliers", flush=True)
    return items


def query_arcgis_free(single_line: str) -> list[dict]:
    params = urllib.parse.urlencode({
        "f": "json",
        "SingleLine": single_line,
        "sourceCountry": "CYP",
        "maxLocations": 3,
        "outFields": "Addr_type,Match_addr",
    })
    url = f"{ARCGIS_URL}?{params}"
    raw = fetch_bytes(url, timeout=15)
    data = json.loads(raw.decode("utf-8"))
    return data.get("candidates") or []


def geocode_missing_via_arcgis(items: list[dict], cache: dict) -> list[dict]:
    missing = [it for it in items if it.get("lat") is None or it.get("lng") is None]
    if not missing:
        return items

    queries_sent = 0
    filled = 0
    cache_dirty = False

    print(f"[info] ArcGIS free geocoding for up to {len(missing)} missing pharmacies (cap: {ARCGIS_MAX_QUERIES_PER_RUN} queries)...", flush=True)

    for item in missing:
        if queries_sent >= ARCGIS_MAX_QUERIES_PER_RUN:
            break

        district = (item.get("district") or "").strip()
        muni = (item.get("municipality") or "").strip()

        for raw_q, q_key in candidate_queries_for_item(item):
            if queries_sent >= ARCGIS_MAX_QUERIES_PER_RUN:
                break

            cache_key = "arcgis:" + q_key
            if cache_key in cache:
                # Ήδη δοκιμασμένο (είτε miss είτε outlier)
                continue

            try:
                candidates = query_arcgis_free(raw_q)
                queries_sent += 1
                time.sleep(0.12)
            except Exception as exc:
                print(f"[warn] ArcGIS error for '{raw_q}': {exc}", flush=True)
                continue

            valid_match = None
            for cand in candidates:
                score = float(cand.get("score") or 0)
                loc = cand.get("location") or {}
                lat = loc.get("y")
                lon = loc.get("x")
                if score < 75 or lat is None or lon is None:
                    continue
                lat_f, lon_f = float(lat), float(lon)
                ok_area, _ = within_expected_area(lat_f, lon_f, district, muni)
                if ok_area:
                    valid_match = {"lat": round(lat_f, 6), "lng": round(lon_f, 6)}
                    break

            if valid_match:
                cache[cache_key] = valid_match
                cache_dirty = True
                item["lat"] = valid_match["lat"]
                item["lng"] = valid_match["lng"]
                item["coord_source"] = "arcgis"
                filled += 1
                break
            else:
                cache[cache_key] = {"miss": True}
                cache_dirty = True

        if queries_sent > 0 and queries_sent % 50 == 0:
            print(f"[info] ArcGIS progress: {queries_sent} queries sent, {filled} valid pins added", flush=True)

    if cache_dirty:
        save_cache(cache)

    print(f"[info] ArcGIS free geocoding done: {filled} new valid pins added ({queries_sent} queries)", flush=True)
    return items


def significant_name_tokens(name: str) -> list[str]:
    cleaned = norm_text(name)
    cleaned = re.sub(r"[^\w\s]", " ", cleaned)
    stop = {"φαρμακειο", "pharmacy", "και", "του", "της", "των", "απο", "ltd", "llc"}
    return [t for t in cleaned.split() if len(t) >= 4 and t not in stop]


def match_with_local_osm_cache(items: list[dict]) -> list[dict]:
    """Εφαρμόζει τοπική OSM cache μόνο αν υπάρχει ήδη το data/osm_pharmacies_cache.json."""
    if not OSM_CACHE_FILE.exists():
        return items
    missing = [it for it in items if it.get("lat") is None or it.get("lng") is None]
    if not missing:
        return items

    try:
        osm_items = json.loads(OSM_CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return items

    by_phone: dict[str, list[dict]] = {}
    for o in osm_items:
        for p8 in o.get("phones", []):
            by_phone.setdefault(p8, []).append(o)

    matched = 0
    for item in missing:
        district = (item.get("district") or "").strip()
        muni = (item.get("municipality") or "").strip()
        item_phones = {
            p for p in (phone_last8(item.get("pharmacy_phone", "")), phone_last8(item.get("home_phone", ""))) if p
        }
        found_osm = None
        for p8 in item_phones:
            for cand in by_phone.get(p8, []):
                ok_area, _ = within_expected_area(cand["lat"], cand["lng"], district, muni)
                if ok_area:
                    found_osm = cand
                    break
            if found_osm:
                break

        if found_osm:
            item["lat"], item["lng"] = found_osm["lat"], found_osm["lng"]
            item["coord_source"] = "osm_phone"
            matched += 1

    if matched:
        print(f"[info] Local OSM cache filled {matched} missing pins", flush=True)
    return items


def apply_manual_overrides(items: list[dict]) -> list[dict]:
    if not OVERRIDES_FILE.exists():
        return items
    try:
        raw = json.loads(OVERRIDES_FILE.read_text(encoding="utf-8"))
        overrides = raw.get("overrides", raw if isinstance(raw, list) else [])
    except Exception as exc:
        print(f"[warn] Could not read {OVERRIDES_FILE}: {exc}", flush=True)
        return items

    applied = 0
    for item in items:
        i_name = norm_text(item.get("name", "")).replace("φαρμακειο", "").strip()
        i_addr = norm_text(item.get("address", ""))
        i_muni = norm_text(item.get("municipality", ""))

        for ov in overrides:
            ov_name = norm_text(ov.get("name", "")).replace("φαρμακειο", "").strip()
            ov_addr = norm_text(ov.get("address", ""))
            ov_muni = norm_text(ov.get("municipality", ""))
            lat = ov.get("lat")
            lng = ov.get("lng")
            if lat is None or lng is None:
                continue

            name_match = bool(ov_name and ov_name in i_name)
            addr_match = bool(ov_addr and ov_addr in i_addr)
            muni_match = (not ov_muni) or (ov_muni in i_muni)

            if muni_match and (name_match or addr_match):
                item["lat"] = round(float(lat), 6)
                item["lng"] = round(float(lng), 6)
                item["coord_source"] = "manual_override"
                applied += 1
                break

    if applied:
        print(f"[info] Applied {applied} manual coordinate overrides", flush=True)
    return items


def build_address_quality_report(items: list[dict]) -> None:
    report_lines: list[str] = []

    known_place_tokens = [
        ("στροβολ", "Στρόβολος"), ("λακαταμ", "Λακατάμεια"), ("εγκωμ", "Έγκωμη"),
        ("αγλαντζ", "Αγλαντζιά"), ("λατσι", "Λατσιά"), ("τσερ", "Τσέρι"),
        ("μεσα γειτον", "Μέσα Γειτονιά"), ("αγιος αθανασ", "Άγιος Αθανάσιος"),
        ("γερμασογ", "Γερμασόγεια"), ("πολεμιδ", "Πολεμίδια"), ("υψων", "Ύψωνας"),
        ("κολοσσ", "Κολόσσι"), ("επισκοπ", "Επισκοπή"), ("παρεκκλησ", "Παρεκκλησιά"),
        ("αραδιππ", "Αραδίππου"), ("λιβαδ", "Λιβάδια"), ("λειβαδ", "Λειβάδια"),
        ("οροκλιν", "Ορόκλινη"), ("κιτι", "Κίτι"), ("δρομολαξ", "Δρομολαξιά"),
        ("γεροσκηπ", "Γεροσκήπου"), ("χλωρακ", "Χλώρακας"), ("πεγει", "Πέγεια"),
        ("παραλιμν", "Παραλίμνι"), ("δερυν", "Δερύνεια"), ("φρεναρ", "Φρέναρος"),
    ]

    for item in items:
        pid = item.get("id", "")
        name = item.get("name", "")
        addr = (item.get("address") or "").strip()
        muni = (item.get("municipality") or "").strip()
        dist = (item.get("district") or "").strip()
        issues: list[str] = []

        addr_norm = norm_text(addr)
        muni_norm = norm_text(muni)

        if not addr or len(addr) < 4:
            issues.append("Κενή ή πολύ σύντομη διεύθυνση")
        else:
            if not re.search(r"\d", addr):
                issues.append("Λείπει αριθμός οδού")

        if not muni:
            issues.append("Λείπει Δήμος/Κοινότητα")
        else:
            for tok, label in known_place_tokens:
                if tok in addr_norm and tok not in muni_norm:
                    if not re.search(rf"(?:λεωφ|οδος|street|ave|αρχιεπισκοπ|επισκοπ|κιτιεως)[\.\s]*{tok}?", addr_norm):
                        issues.append(f"Πιθανή ασυμφωνία: η διεύθυνση αναφέρει '{label}' αλλά ο δήμος είναι '{muni}'")
                        break

        if issues:
            report_lines.append(
                f"- [{pid}] {name} | Δήμος: '{muni}' ({dist}) | Διεύθυνση: '{addr}' -> {', '.join(issues)}"
            )

    header = f"=== ADDRESS & MUNICIPALITY REPORT ({len(report_lines)} εγγραφές για έλεγχο) ==="
    print(header, flush=True)
    for line in report_lines[:40]:
        print(line, flush=True)
    if len(report_lines) > 40:
        print(f"... και άλλες {len(report_lines) - 40} εγγραφές (δες data/address_report.txt)", flush=True)

    REPORT_FILE.write_text("\n".join([header, *report_lines]) + "\n", encoding="utf-8")


def deduplicate_pharmacies(candidates: list[dict]) -> list[dict]:
    merged: list[dict] = []

    for cand in candidates:
        c_name = norm_text(cand.get("name", "")).replace("φαρμακειο", "").strip()
        c_addr = norm_text(cand.get("address", ""))
        c_muni = norm_text(cand.get("municipality", ""))
        c_dist = norm_text(cand.get("district", ""))
        c_p1 = re.sub(r"\D", "", cand.get("pharmacy_phone", "") or "")
        c_p2 = re.sub(r"\D", "", cand.get("home_phone", "") or "")
        c_phones = {p for p in (c_p1, c_p2) if p}

        if is_garbage_row(cand.get("name", ""), cand.get("address", ""), cand.get("municipality", ""), c_p1, c_p2):
            continue

        matched = None
        for existing in merged:
            e_name = norm_text(existing.get("name", "")).replace("φαρμακειο", "").strip()
            e_addr = norm_text(existing.get("address", ""))
            e_muni = norm_text(existing.get("municipality", ""))
            e_dist = norm_text(existing.get("district", ""))
            e_p1 = re.sub(r"\D", "", existing.get("pharmacy_phone", "") or "")
            e_p2 = re.sub(r"\D", "", existing.get("home_phone", "") or "")
            e_phones = {p for p in (e_p1, e_p2) if p}

            same_phone = bool(c_phones and e_phones and (c_phones & e_phones))
            same_person_place = bool(c_name and e_name and len(c_name) >= 3 and c_name == e_name and (not c_muni or not e_muni or c_muni == e_muni or c_dist == e_dist))
            same_addr_muni = bool(c_addr and e_addr and c_addr == e_addr and (not c_muni or not e_muni or c_muni == e_muni))

            if same_phone or same_person_place or same_addr_muni:
                matched = existing
                break

        if matched is None:
            row = dict(cand)
            row["address_extra"] = clean_card_hint(row.get("address_extra"))
            merged.append(row)
        else:
            for field in ["address", "municipality", "district", "pharmacy_phone", "home_phone"]:
                val = cand.get(field)
                if val is not None and str(val).strip() not in ("", "0", "None"):
                    if not matched.get(field) or str(matched.get(field)).strip() in ("", "0"):
                        matched[field] = val
            extra_clean = clean_card_hint(cand.get("address_extra"))
            if extra_clean and not clean_card_hint(matched.get("address_extra")):
                matched["address_extra"] = extra_clean

    for idx, p in enumerate(merged, start=1):
        p["id"] = f"cy-pharm-{idx:04d}"

    return merged


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    candidates: list[dict] = []

    if ONCALL_FILE.exists():
        try:
            oncall_payload = json.loads(ONCALL_FILE.read_text(encoding="utf-8"))
            oncall_items = oncall_payload.get("pharmacies", [])
            for p in oncall_items:
                row = dict(p)
                row["district"] = infer_district(None, None, p.get("district", ""), p.get("municipality", ""))
                row["address_extra"] = clean_card_hint(p.get("address_extra"))
                row["source"] = row.get("source") or "oncall"
                row["lat"] = None
                row["lng"] = None
                row["coord_source"] = None
                candidates.append(row)
            print(f"[info] Loaded {len(oncall_items)} rows from {ONCALL_FILE.name}", flush=True)
        except Exception as exc:
            print(f"[warn] Could not read {ONCALL_FILE}: {exc}", flush=True)

    if SEED_FILE.exists():
        try:
            seed_payload = json.loads(SEED_FILE.read_text(encoding="utf-8"))
            seed_items = seed_payload.get("pharmacies", seed_payload if isinstance(seed_payload, list) else [])
            for p in seed_items:
                row = dict(p)
                row["district"] = infer_district(None, None, p.get("district", ""), p.get("municipality", ""))
                row["address_extra"] = clean_card_hint(p.get("address_extra"))
                row["source"] = row.get("source") or "seed"
                row["lat"] = None
                row["lng"] = None
                row["coord_source"] = None
                candidates.append(row)
            print(f"[info] Loaded {len(seed_items)} rows from {SEED_FILE.name}", flush=True)
        except Exception as exc:
            print(f"[warn] Could not read {SEED_FILE}: {exc}", flush=True)

    candidates.extend(fetch_gov_spreadsheets())
    unique_list = deduplicate_pharmacies(candidates)
    cache = load_cache()
    unique_list = apply_cached_coords(unique_list, cache)
    unique_list = geocode_missing_via_arcgis(unique_list, cache)
    unique_list = match_with_local_osm_cache(unique_list)
    unique_list = apply_manual_overrides(unique_list)
    build_address_quality_report(unique_list)

    with_pins = sum(1 for p in unique_list if p.get("lat") is not None and p.get("lng") is not None)
    now_cy = datetime.now(NICOSIA_TZ)
    output = {
        "updated_at": now_cy.isoformat(),
        "count": len(unique_list),
        "pharmacies": unique_list
    }
    OUT_FILE.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ok] Wrote {len(unique_list)} unique pharmacies ({with_pins} with map pins) to {OUT_FILE}", flush=True)


if __name__ == "__main__":
    main()
