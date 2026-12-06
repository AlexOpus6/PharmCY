import concurrent.futures
import io
import json
import math
import os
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
GOOGLE_MAPS_API_KEY = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
MAX_GOOGLE_REQUESTS = 800

DISTRICT_CENTERS = {
    "Λευκωσία": (35.1667, 33.3667),
    "Λεμεσός": (34.6851, 33.0442),
    "Λάρνακα": (34.9220, 33.6233),
    "Πάφος": (34.7768, 32.4245),
    "Αμμόχωστος": (35.0390, 33.9810),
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
    s = re.sub(r",?\s*(?:κατ\.?|καταστημα|shop|apt\.?|building|μεγαρο|πολυκατοικια)\b.*$", "", s, flags=re.I)
    s = re.sub(r"\bΛεωφ\.?\s*", "Λεωφόρος ", s, flags=re.I)
    s = re.sub(r"\bΑρχ\.?\s*", "Αρχιεπισκόπου ", s, flags=re.I)
    s = re.sub(r"\bΑγ\.?\s*", "Αγίου ", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" ,")
    return s


def query_google_geocode(query_str: str):
    url = "https://maps.googleapis.com/maps/api/geocode/json?" + urllib.parse.urlencode({
        "address": query_str,
        "components": "country:CY",
        "language": "el",
        "key": GOOGLE_MAPS_API_KEY,
    })
    res = fetch_json(url, timeout=8)
    status = res.get("status")
    if status != "OK":
        return None
    results = res.get("results") or []
    if not results:
        return None
    best = results[0]
    geom = best.get("geometry") or {}
    loc = geom.get("location") or {}
    loc_type = geom.get("location_type") or ""
    lat, lon = loc.get("lat"), loc.get("lng")

    if lat is not None and lon is not None and loc_type in {"ROOFTOP", "RANGE_INTERPOLATED", "GEOMETRIC_CENTER"}:
        lat_f, lon_f = float(lat), float(lon)
        if is_in_cyprus(lat_f, lon_f):
            return {"lat": round(lat_f, 6), "lng": round(lon_f, 6), "provider": "google", "precision": loc_type}
    return None


def geocode_with_google(items: list[dict]) -> list[dict]:
    cache = load_cache()
    queries_to_run: dict[str, str] = {}

    for item in items:
        district = item.get("district") or "Λευκωσία"
        clean_addr = clean_address_for_geocode(item.get("address") or "")
        muni = (item.get("municipality") or "").strip()
        if not clean_addr:
            continue

        full_q = f"{clean_addr}, {muni}, {district}, Cyprus".strip(" ,")
        cache_key = "google:" + norm_text(full_q)
        if cache_key not in cache and len(queries_to_run) < MAX_GOOGLE_REQUESTS:
            queries_to_run[cache_key] = full_q

    total_q = len(queries_to_run)
    print(f"[info] Geocoding {total_q} addresses via Google Maps API (hard cap: {MAX_GOOGLE_REQUESTS})...", flush=True)

    done_count = 0
    found_count = 0

    if queries_to_run:
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=8)
        try:
            future_map = {pool.submit(query_google_geocode, q_str): k for k, q_str in queries_to_run.items()}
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
                if done_count % 100 == 0 or done_count == total_q:
                    print(f"[info] Google Geocoding progress: {done_count}/{total_q} ({found_count} exact matches)", flush=True)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    google_applied = 0
    fallback_kept = 0
    missing_coords = 0
    for item in items:
        district = item.get("district") or "Λευκωσία"
        clean_addr = clean_address_for_geocode(item.get("address") or "")
        muni = (item.get("municipality") or "").strip()
        full_q = f"{clean_addr}, {muni}, {district}, Cyprus".strip(" ,")
        g_key = "google:" + norm_text(full_q)

        c = cache.get(g_key)
        if c and c.get("lat") is not None and c.get("lng") is not None:
            item["lat"], item["lng"] = c["lat"], c["lng"]
            item["coord_source"] = "google_exact"
            google_applied += 1
        elif item.get("lat") is not None and item.get("lng") is not None:
            fallback_kept += 1
        else:
            item["lat"] = None
            item["lng"] = None
            item["coord_source"] = None
            missing_coords += 1

    print(f"[info] Google exact applied: {google_applied}, previous exact kept: {fallback_kept}, list-only: {missing_coords}", flush=True)
    save_cache(cache)
    return items


def apply_cached_coords(items: list[dict]) -> list[dict]:
    cache = load_cache()
    applied = 0
    for item in items:
        district = item.get("district") or "Λευκωσία"
        clean_addr = clean_address_for_geocode(item.get("address") or "")
        muni = (item.get("municipality") or "").strip()
        full_q = f"{clean_addr}, {muni}, {district}, Cyprus".strip(" ,")

        g_c = cache.get("google:" + norm_text(full_q))
        a_c = cache.get("arcgis:" + norm_text(full_q))
        c = g_c if (g_c and g_c.get("lat") is not None) else a_c
        if c and c.get("lat") is not None and c.get("lng") is not None:
            item["lat"], item["lng"] = c["lat"], c["lng"]
            item["coord_source"] = "google_exact" if c is g_c else "exact"
            applied += 1
    print(f"[info] Applied {applied} cached coordinates (no API key active)", flush=True)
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
            if cand.get("lat") is not None and cand.get("lng") is not None and cand.get("coord_source") in ("google_exact", "exact"):
                if matched.get("lat") is None or matched.get("coord_source") != "google_exact":
                    matched["lat"] = cand["lat"]
                    matched["lng"] = cand["lng"]
                    matched["coord_source"] = cand.get("coord_source")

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
                row["district"] = infer_district(p.get("lat"), p.get("lng"), p.get("district", ""), p.get("municipality", ""))
                row["source"] = row.get("source") or "oncall"
                if row.get("lat") is not None and row.get("lng") is not None:
                    row["coord_source"] = "exact"
                candidates.append(row)
            print(f"[info] Loaded {len(oncall_items)} rows from {ONCALL_FILE.name}", flush=True)
        except Exception as exc:
            print(f"[warn] Could not read {ONCALL_FILE}: {exc}", flush=True)

    if OUT_FILE.exists():
        try:
            prev_payload = json.loads(OUT_FILE.read_text(encoding="utf-8"))
            prev_items = prev_payload.get("pharmacies", [])
            kept = 0
            for p in prev_items:
                if p.get("lat") is not None and p.get("lng") is not None and p.get("coord_source") in ("google_exact", "exact"):
                    candidates.append(dict(p))
                    kept += 1
            print(f"[info] Preserved {kept} existing exact rows from {OUT_FILE.name}", flush=True)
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

    candidates.extend(fetch_gov_spreadsheets())
    unique_list = deduplicate_pharmacies(candidates)

    if GOOGLE_MAPS_API_KEY:
        unique_list = geocode_with_google(unique_list)
    else:
        unique_list = apply_cached_coords(unique_list)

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
