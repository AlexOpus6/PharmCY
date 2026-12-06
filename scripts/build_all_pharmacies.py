import concurrent.futures
import hashlib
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
OUT_FILE = DATA_DIR / "all_pharmacies.json"
CACHE_FILE = DATA_DIR / "geocode_cache.json"

GOV_PAGE_URL = "https://www.gov.cy/moh-phs/documents/diimereyonta-farmakeia/"

# Ασφαλείς συντεταγμένες εντός στεριάς για επαρχίες, δήμους και κοινότητες Κύπρου
DISTRICT_CENTERS = {
    "Λευκωσία": (35.1667, 33.3667),
    "Λεμεσός": (34.6851, 33.0442),
    "Λάρνακα": (34.9220, 33.6233),
    "Πάφος": (34.7768, 32.4245),
    "Αμμόχωστος": (35.0390, 33.9810),
}

CYPRUS_LOCALITIES = {
    # Λευκωσία
    "λευκωσια": (35.1667, 33.3667),
    "στροβολος": (35.1430, 33.3470),
    "εγκωμη": (35.1610, 33.3210),
    "λακαταμεια": (35.1180, 33.3090),
    "λακαταμια": (35.1180, 33.3090),
    "αγλαντζια": (35.1500, 33.3940),
    "αγιος δομετιος": (35.1740, 33.3370),
    "λατσια": (35.1020, 33.3790),
    "γερι": (35.1060, 33.4210),
    "τσερι": (35.0730, 33.3230),
    "δαλι": (35.0220, 33.4210),
    "περα χωριο": (35.0130, 33.3920),
    "νησου": (35.0150, 33.3860),
    "λυμπια": (34.9990, 33.4610),
    "κοκκινοτριμιθια": (35.1530, 33.2000),
    "παλαιομετοχο": (35.1260, 33.1920),
    "ακακι": (35.1340, 33.1280),
    "περιστερωνα": (35.1310, 33.0780),
    "αστρομεριτης": (35.1410, 33.0380),
    "δευτερα": (35.0830, 33.2750),
    "ψιμολοφου": (35.0630, 33.2620),
    "ανθουπολη": (35.1300, 33.2850),
    "κακοπετρια": (34.9890, 32.9040),
    "ευρυχου": (35.0710, 32.9020),
    "κλιρου": (35.0200, 33.1780),
    "λυθροδοντας": (34.9510, 33.2970),
    # Λεμεσός (όλα αυστηρά εντός στεριάς, βόρεια της ακτογραμμής)
    "λεμεσος": (34.6880, 33.0400),
    "μεσα γειτονια": (34.7020, 33.0470),
    "αγιος αθανασιος": (34.7110, 33.0580),
    "γερμασογεια": (34.7160, 33.0850),
    "κατω πολεμιδια": (34.6920, 33.0050),
    "πανω πολεμιδια": (34.7080, 32.9920),
    "πολεμιδια": (34.6950, 33.0020),
    "υψωνας": (34.6880, 32.9610),
    "κολοσσι": (34.6680, 32.9340),
    "επισκοπη": (34.6710, 32.9020),
    "τραχωνι": (34.6560, 32.9610),
    "παρεκκλησια": (34.7420, 33.1580),
    "πυργος": (34.7410, 33.1830),
    "μουτταγιακα": (34.7220, 33.1010),
    "αγιος τυχων": (34.7260, 33.1400),
    "ζακακι": (34.6590, 33.0030),
    "αγια φυλα": (34.7210, 33.0200),
    "παλωδια": (34.7450, 33.0040),
    "τριμικλινη": (34.8470, 32.9120),
    "πελενδρι": (34.8960, 32.9680),
    "κυπερουντα": (34.9380, 32.9710),
    "αγρος": (34.9180, 33.0200),
    "πισσουρι": (34.6690, 32.7010),
    "παχνα": (34.7790, 32.7940),
    "ερυμη": (34.6780, 32.9190),
    "ερημη": (34.6780, 32.9190),
    # Λάρνακα
    "λαρνακα": (34.9220, 33.6233),
    "αραδιππου": (34.9520, 33.5910),
    "οροκλινη": (34.9820, 33.6530),
    "βοροκλινη": (34.9820, 33.6530),
    "λιβαδια": (34.9500, 33.6300),
    "δρομολαξια": (34.8760, 33.5870),
    "μενεου": (34.8640, 33.5960),
    "κιτι": (34.8480, 33.5730),
    "περβολια": (34.8290, 33.5810),
    "αθηαινου": (35.0620, 33.5410),
    "λευκαρα": (34.8670, 33.3040),
    "πανω λευκαρα": (34.8670, 33.3040),
    "κατω λευκαρα": (34.8620, 33.3180),
    "ξυλοφαγου": (34.9770, 33.8490),
    "ξυλοτυμπου": (35.0170, 33.7420),
    "ορμιδεια": (34.9920, 33.7760),
    "κοφινου": (34.8250, 33.3920),
    "αλυκη": (34.9000, 33.6150),
    "ζυγι": (34.7280, 33.3370),
    "μαζωτος": (34.8030, 33.4860),
    "τερσεφανου": (34.8540, 33.5460),
    "πυλα": (35.0120, 33.6910),
    # Πάφος
    "παφος": (34.7768, 32.4245),
    "γεροσκηπου": (34.7600, 32.4520),
    "χλωρακα": (34.8000, 32.4080),
    "πεγεια": (34.8830, 32.3810),
    "πολις χρυσοχους": (35.0360, 32.4260),
    "πολη χρυσοχους": (35.0360, 32.4260),
    "εμπα": (34.8080, 32.4240),
    "ταλα": (34.8380, 32.4330),
    "κισσονεργα": (34.8230, 32.4010),
    "μεσογη": (34.8150, 32.4550),
    "κουκλια": (34.7080, 32.5750),
    "μανδρια": (34.7160, 32.5330),
    "στρουμπι": (34.8880, 32.4790),
    # Αμμόχωστος
    "παραλιμνι": (35.0390, 33.9810),
    "σωτηρα": (35.0270, 33.9500),
    "δερυνεια": (35.0640, 33.9590),
    "φρεναρος": (35.0410, 33.9220),
    "αυγορου": (35.0360, 33.8390),
    "λιοπετρι": (35.0090, 33.8920),
    "αγια ναπα": (34.9890, 33.9990),
    "πρωταρας": (35.0120, 34.0540),
    "αχνα": (35.0550, 33.7840),
    "δασακι αχνας": (35.0550, 33.7840),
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

    m_norm = norm_text(raw_muni)
    for key, val in [
        ("στροβολ", "Λευκωσία"), ("εγκωμ", "Λευκωσία"), ("λακαταμ", "Λευκωσία"), ("αγλαντζ", "Λευκωσία"), ("δαλ", "Λευκωσία"),
        ("αγιος δομετι", "Λευκωσία"), ("λατσι", "Λευκωσία"), ("τσερ", "Λευκωσία"), ("λυμπ", "Λευκωσία"), ("γερι", "Λευκωσία"),
        ("μεσα γειτον", "Λεμεσός"), ("γερμασογ", "Λεμεσός"), ("πολεμιδ", "Λεμεσός"), ("αγιος αθανασ", "Λεμεσός"), ("υψων", "Λεμεσός"),
        ("κολοσσ", "Λεμεσός"), ("επισκοπ", "Λεμεσός"), ("παρεκκλησ", "Λεμεσός"), ("τραχων", "Λεμεσός"),
        ("αραδιππ", "Λάρνακα"), ("οροκλιν", "Λάρνακα"), ("λιβαδ", "Λάρνακα"), ("αθηαιν", "Λάρνακα"), ("λευκαρ", "Λάρνακα"),
        ("κιτι", "Λάρνακα"), ("δρομολαξ", "Λάρνακα"), ("ξυλοφαγ", "Λάρνακα"),
        ("γεροσκηπ", "Πάφος"), ("χρυσοχ", "Πάφος"), ("χλωρακ", "Πάφος"), ("πεγει", "Πάφος"), ("πολις", "Πάφος"), ("εμπα", "Πάφος"),
        ("παραλιμν", "Αμμόχωστος"), ("σωτηρ", "Αμμόχωστος"), ("φρεναρ", "Αμμόχωστος"), ("δερυν", "Αμμόχωστος"), ("αγια ναπ", "Αμμόχωστος"),
    ]:
        if key in m_norm:
            return val

    if lat is not None and lon is not None:
        return min(DISTRICT_CENTERS.items(), key=lambda item: haversine_km(lat, lon, item[1][0], item[1][1]))[0]

    return "Λευκωσία"


def is_in_cyprus(lat: float, lon: float) -> bool:
    return 34.55 <= lat <= 35.75 and 32.25 <= lon <= 34.65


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


def fetch_json(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 5):
    raw = fetch_bytes(url, data=data, headers=headers, timeout=timeout)
    return json.loads(raw.decode("utf-8"))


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


def extract_pharmacies_from_rows(rows: list[list[str]], fallback_district: str = "", is_private_list: bool = False) -> list[dict]:
    found: list[dict] = []
    col_map = detect_column_map(rows)

    for r in rows:
        non_empty = [c for c in r if c and c.strip() and c.strip() != "0"]
        if len(non_empty) < 2:
            continue

        joined_norm = norm_text(" ".join(non_empty))
        if any(kw in joined_norm for kw in ["ημερομηνια", "επιθετο", "συμπληρωματικη διευθυνση", "τηλεφωνο φαρμακειου", "τηλεφωνο οικιας", "καταλογος ιδιωτικων"]):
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
        address_extra = get_col("address_extra")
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
                if norm_text(c_clean) in {"δευτερα", "τριτη", "τεταρτη", "πεμπτη", "παρασκευη", "σαββατο", "κυριακη"}:
                    continue
                if re.match(r"^\d+$", c_clean):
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
                address_extra = text_cells[0]
                text_cells = text_cells[1:]
            if not muni and text_cells:
                muni = text_cells[-1]

        if len(raw_name) < 2:
            continue

        if not norm_text(raw_name).startswith("φαρμακει"):
            display_name = f"Φαρμακείο {raw_name}"
        else:
            display_name = raw_name

        district = infer_district(None, None, fallback_district or raw_dist, muni)

        found.append({
            "name": display_name,
            "address": address,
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


def query_photon(query_str: str):
    url = "https://photon.komoot.io/api/?" + urllib.parse.urlencode({
        "q": query_str,
        "limit": 1,
        "lat": 35.10,
        "lon": 33.30
    })
    res = fetch_json(url, timeout=5)
    feats = res.get("features") or []
    if not feats:
        return None
    coords = (feats[0].get("geometry") or {}).get("coordinates") or []
    if len(coords) >= 2:
        lon, lat = float(coords[0]), float(coords[1])
        if is_in_cyprus(lat, lon):
            return {"lat": round(lat, 6), "lng": round(lon, 6)}
    return None


def lookup_locality_coords(muni: str, district: str, unique_seed: str) -> tuple[float, float]:
    m_norm = norm_text(muni)
    base = None
    if m_norm:
        if m_norm in CYPRUS_LOCALITIES:
            base = CYPRUS_LOCALITIES[m_norm]
        else:
            for k, v in CYPRUS_LOCALITIES.items():
                if k in m_norm or m_norm in k:
                    base = v
                    break
    if base is None:
        base = DISTRICT_CENTERS.get(district, (35.1667, 33.3667))

    # Ελάχιστη ντετερμινιστική μετατόπιση (~80-150μ) ώστε να μην επικαλύπτονται ακριβώς τα pins
    h = hashlib.md5(unique_seed.encode("utf-8")).hexdigest()
    angle = (int(h[:6], 16) % 360) * (math.pi / 180.0)
    radius = 0.0006 + ((int(h[6:10], 16) % 100) / 100.0) * 0.0010
    return (round(base[0] + math.sin(angle) * radius, 6), round(base[1] + math.cos(angle) * radius, 6))


def geocode_with_budget(items: list[dict], max_seconds: int = 75) -> list[dict]:
    cache = load_cache()
    queries_to_run: dict[str, str] = {}

    for item in items:
        has_exact = item.get("lat") is not None and item.get("lng") is not None and item.get("coord_source") != "locality_fallback"
        if has_exact:
            continue
        district = item.get("district") or "Λευκωσία"
        addr = (item.get("address") or "").strip()
        muni = (item.get("municipality") or "").strip()

        full_q = f"{addr}, {muni}, {district}, Cyprus".strip(" ,")
        full_key = norm_text(full_q)
        if full_key and len(full_key) >= 6 and full_key not in cache:
            queries_to_run[full_key] = full_q

    total_q = len(queries_to_run)
    print(f"[info] Geocoding up to {total_q} uncached street queries (budget: {max_seconds}s)...", flush=True)

    start_ts = time.monotonic()
    done_count = 0
    found_count = 0

    if queries_to_run:
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
        try:
            future_map = {pool.submit(query_photon, q_str): k for k, q_str in queries_to_run.items()}
            for fut in concurrent.futures.as_completed(future_map):
                k = future_map[fut]
                done_count += 1
                try:
                    coords = fut.result(timeout=5)
                except Exception:
                    coords = None
                if coords:
                    cache[k] = coords
                    found_count += 1
                if done_count % 100 == 0 or done_count == total_q:
                    print(f"[info] Geocode progress: {done_count}/{total_q} ({found_count} resolved)", flush=True)
                if (time.monotonic() - start_ts) >= max_seconds:
                    print(f"[info] Reached {max_seconds}s geocode budget; saving progress and continuing.", flush=True)
                    break
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    exact_count = 0
    fallback_count = 0
    for item in items:
        has_exact = item.get("lat") is not None and item.get("lng") is not None and item.get("coord_source") != "locality_fallback"
        if has_exact:
            item["coord_source"] = item.get("coord_source") or "exact"
            continue

        district = item.get("district") or "Λευκωσία"
        addr = (item.get("address") or "").strip()
        muni = (item.get("municipality") or "").strip()
        full_key = norm_text(f"{addr}, {muni}, {district}, Cyprus".strip(" ,"))

        if cache.get(full_key):
            c = cache[full_key]
            item["lat"], item["lng"] = c["lat"], c["lng"]
            item["coord_source"] = "exact"
            exact_count += 1
        else:
            lat, lng = lookup_locality_coords(muni, district, f"{item.get('name', '')}|{addr}|{muni}")
            item["lat"], item["lng"] = lat, lng
            item["coord_source"] = "locality_fallback"
            fallback_count += 1

    print(f"[info] Coords applied -> new exact: {exact_count}, safe locality fallback: {fallback_count}", flush=True)
    save_cache(cache)
    return items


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
            merged.append(dict(cand))
        else:
            for field in ["address", "address_extra", "municipality", "district", "pharmacy_phone", "home_phone"]:
                val = cand.get(field)
                if val is not None and str(val).strip() not in ("", "0", "None"):
                    if not matched.get(field) or str(matched.get(field)).strip() in ("", "0"):
                        matched[field] = val
            # Προτίμηση σε ακριβείς συντεταγμένες έναντι fallback
            if cand.get("lat") is not None and cand.get("lng") is not None:
                if matched.get("lat") is None or matched.get("coord_source") == "locality_fallback":
                    if cand.get("coord_source") != "locality_fallback":
                        matched["lat"] = cand["lat"]
                        matched["lng"] = cand["lng"]
                        matched["coord_source"] = cand.get("coord_source") or "exact"

    for idx, p in enumerate(merged, start=1):
        p["id"] = f"cy-pharm-{idx:04d}"

    return merged


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    candidates: list[dict] = []

    # 1. Φόρτωση υπαρχουσών ακριβών συντεταγμένων από pharmacies.json (εφημερίες)
    if ONCALL_FILE.exists():
        try:
            oncall_payload = json.loads(ONCALL_FILE.read_text(encoding="utf-8"))
            oncall_items = oncall_payload.get("pharmacies", [])
            for p in oncall_items:
                row = dict(p)
                row["district"] = infer_district(p.get("lat"), p.get("lng"), p.get("district", ""), p.get("municipality", ""))
                row["source"] = row.get("source") or "oncall"
                if row.get("lat") is not None and row.get("lng") is not None:
                    row["coord_source"] = "exact"
                candidates.append(row)
            print(f"[info] Loaded {len(oncall_items)} rows from {ONCALL_FILE.name}", flush=True)
        except Exception as exc:
            print(f"[warn] Could not read {ONCALL_FILE}: {exc}", flush=True)

    # 2. Διατήρηση ήδη έγκυρων συντεταγμένων από το προηγούμενο all_pharmacies.json
    if OUT_FILE.exists():
        try:
            prev_payload = json.loads(OUT_FILE.read_text(encoding="utf-8"))
            prev_items = prev_payload.get("pharmacies", [])
            kept = 0
            for p in prev_items:
                if p.get("lat") is not None and p.get("lng") is not None and p.get("coord_source") != "locality_fallback":
                    row = dict(p)
                    row["coord_source"] = "exact"
                    candidates.append(row)
                    kept += 1
            print(f"[info] Preserved {kept} existing geocoded rows from {OUT_FILE.name}", flush=True)
        except Exception as exc:
            print(f"[warn] Could not read previous {OUT_FILE}: {exc}", flush=True)

    if SEED_FILE.exists():
        try:
            seed_payload = json.loads(SEED_FILE.read_text(encoding="utf-8"))
            seed_items = seed_payload.get("pharmacies", seed_payload if isinstance(seed_payload, list) else [])
            for p in seed_items:
                row = dict(p)
                row["district"] = infer_district(p.get("lat"), p.get("lng"), p.get("district", ""), p.get("municipality", ""))
                row["source"] = row.get("source") or "seed"
                candidates.append(row)
            print(f"[info] Loaded {len(seed_items)} rows from {SEED_FILE.name}", flush=True)
        except Exception as exc:
            print(f"[warn] Could not read {SEED_FILE}: {exc}", flush=True)

    # 3. Φόρτωση όλων των spreadsheets από gov.cy
    candidates.extend(fetch_gov_spreadsheets())
    unique_list = deduplicate_pharmacies(candidates)
    unique_list = geocode_with_budget(unique_list, max_seconds=75)

    now_cy = datetime.now(NICOSIA_TZ)
    output = {
        "updated_at": now_cy.isoformat(),
        "count": len(unique_list),
        "pharmacies": unique_list
    }
    OUT_FILE.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ok] Wrote {len(unique_list)} unique pharmacies to {OUT_FILE}", flush=True)


if __name__ == "__main__":
    main()
