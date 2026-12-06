import concurrent.futures
import io
import json
import math
import os
import re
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

GOV_PAGE_URL = "https://www.gov.cy/moh-phs/documents/diimereyonta-farmakeia/"
GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
MAX_GOOGLE_REQUESTS = 400

DISTRICT_CENTERS = {
    "Λευκωσία": (35.1667, 33.3667),
    "Λεμεσός": (34.6851, 33.0442),
    "Λάρνακα": (34.9220, 33.6233),
    "Πάφος": (34.7768, 32.4245),
    "Αμμόχωστος": (35.0390, 33.9810),
}

MUNI_TO_DISTRICT = [
    ("στροβολ", "Λευκωσία"), ("εγκωμ", "Λευκωσία"), ("λακαταμ", "Λευκωσία"), ("αγλαντζ", "Λευκωσία"),
    ("δαλ", "Λευκωσία"), ("αγιος δομετι", "Λευκωσία"), ("λατσι", "Λευκωσία"), ("τσερ", "Λευκωσία"),
    ("λυμπ", "Λευκωσία"), ("γερι", "Λευκωσία"), ("κακοπετρι", "Λευκωσία"), ("παλαιοχωρ", "Λευκωσία"),
    ("κατω πυργ", "Λευκωσία"), ("αστρομαριτ", "Λευκωσία"), ("πανω δευτερ", "Λευκωσία"),
    ("μεσα γειτον", "Λεμεσός"), ("γερμασογ", "Λεμεσός"), ("πολεμιδ", "Λεμεσός"), ("αγιος αθανασ", "Λεμεσός"),
    ("υψων", "Λεμεσός"), ("κολοσσ", "Λεμεσός"), ("επισκοπ", "Λεμεσός"), ("παρεκκλησ", "Λεμεσός"),
    ("τραχων", "Λεμεσός"), ("παραμυθ", "Λεμεσός"), ("παλωδει", "Λεμεσός"), ("μονιατ", "Λεμεσός"),
    ("αγιος τυχων", "Λεμεσός"), ("χαλκουτσ", "Λεμεσός"), ("αγιος νικολα", "Λεμεσός"),
    ("αραδιππ", "Λάρνακα"), ("οροκλιν", "Λάρνακα"), ("λιβαδ", "Λάρνακα"), ("αθηαιν", "Λάρνακα"),
    ("λευκαρ", "Λάρνακα"), ("κιτι", "Λάρνακα"), ("δρομολαξ", "Λάρνακα"), ("ξυλοφαγ", "Λάρνακα"),
    ("γεροσκηπ", "Πάφος"), ("χρυσοχ", "Πάφος"), ("χλωρακ", "Πάφος"), ("πεγει", "Πάφος"),
    ("πολις", "Πάφος"), ("εμπα", "Πάφος"),
    ("παραλιμν", "Αμμόχωστος"), ("σωτηρ", "Αμμόχωστος"), ("φρεναρ", "Αμμόχωστος"),
    ("δερυν", "Αμμόχωστος"), ("αγια ναπ", "Αμμόχωστος"), ("λιοπετρ", "Αμμόχωστος"),
]

MUNI_CENTERS = {
    "μεσα γειτον": (34.7000, 33.0480),
    "αγιος αθανασ": (34.7130, 33.0580),
    "γερμασογ": (34.7000, 33.0830),
    "πολεμιδ": (34.6960, 33.0050),
    "υψων": (34.6880, 32.9630),
    "κολοσσ": (34.6810, 32.9360),
    "επισκοπ": (34.6710, 32.8990),
    "παρεκκλησ": (34.7250, 33.1530),
    "τραχων": (34.6750, 32.9760),
    "παραμυθ": (34.7490, 32.9870),
    "παλωδει": (34.7340, 32.9960),
    "στροβολ": (35.1480, 33.3420),
    "εγκωμ": (35.1610, 33.3140),
    "λακαταμ": (35.1180, 33.3070),
    "αγλαντζ": (35.1510, 33.3950),
    "δαλ": (35.0250, 33.4220),
    "αγιος δομετι": (35.1740, 33.3370),
    "λατσι": (35.1050, 33.3820),
    "τσερ": (35.0750, 33.3180),
    "γερι": (35.1060, 33.4180),
    "αραδιππ": (34.9520, 33.5910),
    "οροκλιν": (34.9780, 33.6550),
    "λιβαδ": (34.9510, 33.6270),
    "κιτι": (34.8470, 33.5730),
    "δρομολαξ": (34.8770, 33.5880),
    "γεροσκηπ": (34.7610, 32.4530),
    "χλωρακ": (34.7980, 32.4110),
    "πεγει": (34.8830, 32.3820),
    "πολις": (35.0350, 32.4250),
    "παραλιμν": (35.0390, 33.9810),
    "σωτηρ": (35.0270, 33.9520),
    "φρεναρ": (35.0420, 33.9230),
    "δερυν": (35.0650, 33.9610),
    "αγια ναπ": (34.9820, 34.0010),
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


def find_muni_center(muni: str) -> tuple[str, tuple[float, float]] | None:
    mn = norm_text(muni)
    for key, coords in MUNI_CENTERS.items():
        if key in mn:
            return key, coords
    return None


def within_expected_area(lat: float, lon: float, district: str, muni: str) -> tuple[bool, str]:
    muni_match = find_muni_center(muni)
    if muni_match:
        m_key, (m_lat, m_lon) = muni_match
        dist_km = haversine_km(lat, lon, m_lat, m_lon)
        if dist_km > 14.0:
            return False, f"far_from_muni({m_key}:{dist_km:.1f}km)"
        return True, "ok"

    d_center = DISTRICT_CENTERS.get(district)
    if d_center:
        dist_km = haversine_km(lat, lon, d_center[0], d_center[1])
        if dist_km > 45.0:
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


def fetch_json(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 8):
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


def clean_address_for_geocode(addr: str) -> str:
    s = (addr or "").replace("\n", " ").strip()
    s = re.split(r",?\s*(?:κατ\.?|καταστημα|shop|apt\.?|building|μεγαρο|πολυκατοικια|παρα\s+την|πλησιον|απεναντι)", s, maxsplit=1, flags=re.I)[0]
    s = re.sub(r"\s+", " ", s).strip(" ,")
    return s


def build_google_queries(item: dict) -> list[str]:
    district = (item.get("district") or "").strip()
    clean_addr = clean_address_for_geocode(item.get("address") or "")
    muni = (item.get("municipality") or "").strip()
    queries: list[str] = []

    if clean_addr:
        q1 = ", ".join(p for p in [clean_addr, muni, district, "Cyprus"] if p)
        queries.append(q1)

        street_only = re.sub(r"\b\d+[α-ωa-zA-Z]?\b", "", clean_addr)
        street_only = re.sub(r"\s+", " ", street_only).strip(" ,")
        if street_only and len(street_only) >= 3 and street_only != clean_addr:
            q2 = ", ".join(p for p in [street_only, muni, district, "Cyprus"] if p)
            if q2 not in queries:
                queries.append(q2)
    return queries


def query_google_geocode(query_str: str, district: str = "", muni: str = "", label: str = ""):
    url = "https://maps.googleapis.com/maps/api/geocode/json?" + urllib.parse.urlencode({
        "address": query_str,
        "components": "country:CY",
        "language": "el",
        "key": GOOGLE_MAPS_API_KEY,
    })
    res = fetch_json(url, timeout=8)
    if res.get("status") != "OK":
        return None
    results = res.get("results") or []
    if not results:
        return None

    for cand in results[:3]:
        geom = cand.get("geometry") or {}
        loc = geom.get("location") or {}
        loc_type = geom.get("location_type") or ""
        lat, lon = loc.get("lat"), loc.get("lng")

        if lat is None or lon is None:
            continue
        if loc_type not in {"ROOFTOP", "RANGE_INTERPOLATED", "GEOMETRIC_CENTER"}:
            continue
        lat_f, lon_f = float(lat), float(lon)
        if not is_in_cyprus(lat_f, lon_f):
            continue

        ok_area, reason = within_expected_area(lat_f, lon_f, district, muni)
        if not ok_area:
            print(f"[skip-outlier] {label} | q='{query_str}' -> {reason}", flush=True)
            continue

        return {
            "lat": round(lat_f, 6),
            "lng": round(lon_f, 6),
            "provider": "google",
            "precision": loc_type,
        }

    return None


def geocode_with_google(items: list[dict]) -> list[dict]:
    cache = load_cache()
    # Καθαρίζουμε μόνο null ή εκτός περιοχής cached εγγραφές Google
    for k, val in list(cache.items()):
        if str(k).startswith("google:") and isinstance(val, dict) and val.get("lat") is not None:
            pass
        elif str(k).startswith("google:"):
            del cache[k]

    queries_to_run: dict[str, tuple[str, str, str, str]] = {}

    for item in items:
        district = (item.get("district") or "").strip()
        muni = (item.get("municipality") or "").strip()
        label = f"{item.get('name', '')} ({muni})"
        for q_str in build_google_queries(item):
            cache_key = "google:" + norm_text(q_str)
            existing = cache.get(cache_key)
            if existing and existing.get("lat") is not None:
                ok_area, _ = within_expected_area(float(existing["lat"]), float(existing["lng"]), district, muni)
                if ok_area:
                    break
            if cache_key not in cache and len(queries_to_run) < MAX_GOOGLE_REQUESTS:
                queries_to_run[cache_key] = (q_str, district, muni, label)

    total_q = len(queries_to_run)
    print(f"[info] Geocoding {total_q} missing queries via Google Maps API (hard cap: {MAX_GOOGLE_REQUESTS})...", flush=True)

    done_count = 0
    found_count = 0

    if queries_to_run:
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=8)
        try:
            future_map = {
                pool.submit(query_google_geocode, q_str, dist, m, lbl): k
                for k, (q_str, dist, m, lbl) in queries_to_run.items()
            }
            for fut in concurrent.futures.as_completed(future_map):
                k = future_map[fut]
                done_count += 1
                try:
                    coords = fut.result(timeout=10)
                except Exception:
                    coords = None
                cache[k] = coords
                if coords:
                    found_count += 1
                if done_count % 150 == 0 or done_count == total_q:
                    print(f"[info] Google Geocoding progress: {done_count}/{total_q} ({found_count} valid matches)", flush=True)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    google_applied = 0
    missing_coords = 0
    for item in items:
        district = (item.get("district") or "").strip()
        muni = (item.get("municipality") or "").strip()
        matched_coords = None
        for q_str in build_google_queries(item):
            c = cache.get("google:" + norm_text(q_str))
            if c and c.get("lat") is not None and c.get("lng") is not None:
                ok_area, _ = within_expected_area(float(c["lat"]), float(c["lng"]), district, muni)
                if ok_area:
                    matched_coords = c
                    break

        if matched_coords:
            item["lat"], item["lng"] = matched_coords["lat"], matched_coords["lng"]
            item["coord_source"] = "google_exact"
            google_applied += 1
        else:
            item["lat"] = None
            item["lng"] = None
            item["coord_source"] = None
            missing_coords += 1

    print(f"[info] Google valid pins applied: {google_applied}, list-only: {missing_coords}", flush=True)
    save_cache(cache)
    return items


def apply_cached_coords(items: list[dict]) -> list[dict]:
    cache = load_cache()
    applied = 0
    for item in items:
        district = (item.get("district") or "").strip()
        muni = (item.get("municipality") or "").strip()
        matched = None
        source_label = None

        for q_str in build_google_queries(item):
            g_c = cache.get("google:" + norm_text(q_str))
            if g_c and g_c.get("lat") is not None and g_c.get("lng") is not None:
                ok_area, _ = within_expected_area(float(g_c["lat"]), float(g_c["lng"]), district, muni)
                if ok_area:
                    matched = g_c
                    source_label = "google_exact"
                    break

        if matched is None:
            for q_str in build_google_queries(item):
                a_c = cache.get("arcgis:" + norm_text(q_str))
                if a_c and a_c.get("lat") is not None and a_c.get("lng") is not None:
                    ok_area, _ = within_expected_area(float(a_c["lat"]), float(a_c["lng"]), district, muni)
                    if ok_area:
                        matched = a_c
                        source_label = "exact"
                        break

        if matched:
            item["lat"], item["lng"] = matched["lat"], matched["lng"]
            item["coord_source"] = source_label
            applied += 1
        else:
            item["lat"] = None
            item["lng"] = None
            item["coord_source"] = None
    print(f"[info] Applied {applied} cached coordinates (no API key active)", flush=True)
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

    if GOOGLE_MAPS_API_KEY:
        unique_list = geocode_with_google(unique_list)
    else:
        unique_list = apply_cached_coords(unique_list)

    unique_list = apply_manual_overrides(unique_list)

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
