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

DISTRICT_CENTERS = {
    "Λευκωσία": (35.1667, 33.3667),
    "Λεμεσός": (34.6851, 33.0442),
    "Λάρνακα": (34.9181, 33.6233),
    "Πάφος": (34.7754, 32.4218),
    "Αμμόχωστος": (35.0355, 33.9800),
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
        ("μεσα γειτον", "Λεμεσός"), ("γερμασογ", "Λεμεσός"), ("πολεμιδ", "Λεμεσός"), ("αγιος αθανασ", "Λεμεσός"), ("υψων", "Λεμεσός"),
        ("αραδιππ", "Λάρνακα"), ("οροκλιν", "Λάρνακα"), ("λιβαδ", "Λάρνακα"), ("αθηαιν", "Λάρνακα"),
        ("γεροσκηπ", "Πάφος"), ("χρυσοχ", "Πάφος"), ("χλωρακ", "Πάφος"), ("πεγει", "Πάφος"),
        ("παραλιμν", "Αμμόχωστος"), ("σωτηρ", "Αμμόχωστος"), ("φρεναρ", "Αμμόχωστος"), ("δερυν", "Αμμόχωστος"), ("αγια ναπ", "Αμμόχωστος"),
    ]:
        if key in m_norm:
            return val

    if lat is not None and lon is not None:
        return min(DISTRICT_CENTERS.items(), key=lambda item: haversine_km(lat, lon, item[1][0], item[1][1]))[0]

    return "Λευκωσία"


def is_in_cyprus(lat: float, lon: float) -> bool:
    return 34.45 <= lat <= 35.80 and 32.15 <= lon <= 34.75


def fetch_bytes(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 30) -> bytes:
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


def fetch_json(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 25):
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


def extract_pharmacies_from_rows(rows: list[list[str]], fallback_district: str = "") -> list[dict]:
    found: list[dict] = []
    for r in rows:
        non_empty = [c for c in r if c and c != "0"]
        if len(non_empty) < 2:
            continue
        joined_norm = norm_text(" ".join(non_empty))
        if any(kw in joined_norm for kw in ["επαρχια", "ονοματεπωνυμο", "διευθυνση", "τηλεφωνο", "δημος", "κοινοτητα", "ημερομηνια"]):
            continue

        phone_match = ""
        for cell in non_empty:
            m = re.search(r"(?:\+?357\s*)?(?:2\d|9\d|7\d)[\s\-]?\d{5,6}", cell)
            if m:
                phone_match = re.sub(r"\s+", "", m.group(0))
                if not phone_match.startswith("+357"):
                    phone_match = "+357" + phone_match
                break

        district = infer_district(None, None, fallback_district or non_empty[0], " ".join(non_empty))
        name = non_empty[1] if len(non_empty) > 1 and not re.match(r"^\d{4}-\d{2}-\d{2}$", non_empty[1]) else non_empty[0]
        address = ""
        muni = ""
        for cell in non_empty[2:]:
            if cell == phone_match or re.search(r"(?:\+?357\s*)?(?:2\d|9\d|7\d)[\s\-]?\d{5,6}", cell):
                continue
            if not address:
                address = cell
            elif not muni:
                muni = cell

        if name and len(name.strip()) >= 2:
            found.append({
                "name": name.strip(),
                "address": address.strip(),
                "address_extra": "",
                "municipality": muni.strip(),
                "district": district,
                "pharmacy_phone": phone_match,
                "home_phone": "",
                "lat": None,
                "lng": None,
                "source": "gov_cy"
            })
    return found


def fetch_gov_spreadsheets() -> list[dict]:
    items: list[dict] = []
    try:
        html = fetch_bytes(GOV_PAGE_URL).decode("utf-8", errors="ignore")
    except Exception as exc:
        print(f"[warn] Could not load gov.cy page: {exc}")
        return items

    links = re.findall(r'href=["\']([^"\']+\.(?:xlsx|xls))["\']', html, flags=re.I)
    unique_urls: list[str] = []
    for href in links:
        full_url = urllib.parse.urljoin(GOV_PAGE_URL, href)
        if full_url not in unique_urls:
            unique_urls.append(full_url)

    print(f"[info] Found {len(unique_urls)} spreadsheet links on gov.cy")
    for url in unique_urls:
        decoded_name = urllib.parse.unquote(url).split("/")[-1]
        hint_district = infer_district(None, None, decoded_name, "")
        try:
            raw = fetch_bytes(url)
            rows = parse_spreadsheet_bytes(raw, url)
            extracted = extract_pharmacies_from_rows(rows, fallback_district=hint_district)
            print(f"[info] {decoded_name} -> {len(extracted)} rows (raw rows: {len(rows)})")
            items.extend(extracted)
        except Exception as exc:
            print(f"[warn] Failed parsing {decoded_name}: {exc}")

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
    res = fetch_json(url, timeout=12)
    feats = res.get("features") or []
    if not feats:
        return None
    coords = (feats[0].get("geometry") or {}).get("coordinates") or []
    if len(coords) >= 2:
        lon, lat = float(coords[0]), float(coords[1])
        if is_in_cyprus(lat, lon):
            return {"lat": lat, "lng": lon}
    return None


def query_nominatim(query_str: str):
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({
        "q": query_str,
        "format": "json",
        "limit": 1,
        "countrycodes": "cy",
        "email": "pharmcy-app@example.org"
    })
    results = fetch_json(url, timeout=15)
    if results:
        lat, lon = float(results[0]["lat"]), float(results[0]["lon"])
        if is_in_cyprus(lat, lon):
            return {"lat": lat, "lng": lon}
    return None


def deterministic_fallback_coords(key: str, district: str) -> dict:
    base_lat, base_lon = DISTRICT_CENTERS.get(district, (35.1667, 33.3667))
    digest = hashlib.md5(key.encode("utf-8")).hexdigest()
    # Deterministic spread (~0.5 to 4 km) within district so pins don't overlap on a single point
    angle = (int(digest[:8], 16) % 3600) / 3600.0 * 2.0 * math.pi
    radius_deg = 0.004 + ((int(digest[8:16], 16) % 1000) / 1000.0) * 0.032
    return {
        "lat": round(base_lat + math.sin(angle) * radius_deg, 6),
        "lng": round(base_lon + math.cos(angle) * radius_deg, 6),
    }


def geocode_all(items: list[dict]) -> list[dict]:
    cache = load_cache()
    missing_queries: dict[str, tuple[str, str]] = {}

    for item in items:
        if item.get("lat") is not None and item.get("lng") is not None:
            continue
        district = item.get("district") or "Λευκωσία"
        query_str = f"{item.get('address', '')}, {item.get('municipality', '')}, {district}, Cyprus".strip(" ,")
        key = norm_text(query_str) or norm_text(f"{item.get('name', '')}, {district}, Cyprus")
        if key and key not in cache:
            missing_queries[key] = (query_str, district)

    print(f"[info] Geocoding {len(missing_queries)} uncached queries via Photon...")
    if missing_queries:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            future_map = {
                pool.submit(query_photon, q_str): (k, q_str, dist)
                for k, (q_str, dist) in missing_queries.items()
            }
            for fut in concurrent.futures.as_completed(future_map):
                k, q_str, dist = future_map[fut]
                try:
                    coords = fut.result()
                except Exception:
                    coords = None
                if coords:
                    cache[k] = coords

    # Secondary pass via Nominatim for anything Photon didn't resolve
    still_missing = [(k, q_str, dist) for k, (q_str, dist) in missing_queries.items() if k not in cache]
    if still_missing:
        print(f"[info] Checking {len(still_missing)} remaining queries via Nominatim...")
        for k, q_str, dist in still_missing[:80]:
            try:
                coords = query_nominatim(q_str)
                if coords:
                    cache[k] = coords
                time.sleep(1.1)
            except Exception:
                time.sleep(1.1)

    # Apply coordinates (cached/resolved or deterministic district fallback so 100% have coords)
    fallback_count = 0
    for item in items:
        if item.get("lat") is not None and item.get("lng") is not None:
            continue
        district = item.get("district") or "Λευκωσία"
        query_str = f"{item.get('address', '')}, {item.get('municipality', '')}, {district}, Cyprus".strip(" ,")
        key = norm_text(query_str) or norm_text(f"{item.get('name', '')}, {district}, Cyprus")
        coords = cache.get(key)
        if not coords:
            coords = deterministic_fallback_coords(key or item.get("name", "pharm"), district)
            if key:
                cache[key] = coords
            fallback_count += 1
        item["lat"] = coords["lat"]
        item["lng"] = coords["lng"]

    print(f"[info] Assigned district-spread fallback coordinates to {fallback_count} items")
    save_cache(cache)
    return items


def deduplicate_pharmacies(candidates: list[dict]) -> list[dict]:
    merged: list[dict] = []

    for cand in candidates:
        c_name = norm_text(cand.get("name", ""))
        c_addr = norm_text(cand.get("address", ""))
        c_lat = cand.get("lat")
        c_lng = cand.get("lng")

        matched = None
        for existing in merged:
            e_name = norm_text(existing.get("name", ""))
            e_addr = norm_text(existing.get("address", ""))
            same_name = bool(c_name and e_name and (c_name == e_name or c_name in e_name or e_name in c_name))
            same_addr = bool(c_addr and e_addr and c_addr == e_addr)
            close_dist = False
            if c_lat is not None and c_lng is not None and existing.get("lat") is not None and existing.get("lng") is not None:
                close_dist = haversine_km(float(c_lat), float(c_lng), float(existing["lat"]), float(existing["lng"])) < 0.05

            if (same_name and (same_addr or close_dist)) or (same_addr and close_dist):
                matched = existing
                break

        if matched is None:
            merged.append(dict(cand))
        else:
            for field in ["address", "address_extra", "municipality", "district", "pharmacy_phone", "home_phone", "lat", "lng"]:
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
                row["district"] = infer_district(p.get("lat"), p.get("lng"), p.get("district", ""), p.get("municipality", ""))
                row["source"] = row.get("source") or "oncall"
                candidates.append(row)
            print(f"[info] Loaded {len(oncall_items)} rows from {ONCALL_FILE.name}")
        except Exception as exc:
            print(f"[warn] Could not read {ONCALL_FILE}: {exc}")

    if SEED_FILE.exists():
        try:
            seed_payload = json.loads(SEED_FILE.read_text(encoding="utf-8"))
            seed_items = seed_payload.get("pharmacies", seed_payload if isinstance(seed_payload, list) else [])
            for p in seed_items:
                row = dict(p)
                row["district"] = infer_district(p.get("lat"), p.get("lng"), p.get("district", ""), p.get("municipality", ""))
                row["source"] = row.get("source") or "seed"
                candidates.append(row)
            print(f"[info] Loaded {len(seed_items)} rows from {SEED_FILE.name}")
        except Exception as exc:
            print(f"[warn] Could not read {SEED_FILE}: {exc}")

    candidates.extend(fetch_gov_spreadsheets())
    unique_list = deduplicate_pharmacies(candidates)
    unique_list = geocode_all(unique_list)

    now_cy = datetime.now(NICOSIA_TZ)
    output = {
        "updated_at": now_cy.isoformat(),
        "count": len(unique_list),
        "pharmacies": unique_list
    }
    OUT_FILE.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ok] Wrote {len(unique_list)} unique pharmacies with coordinates to {OUT_FILE}")


if __name__ == "__main__":
    main()
