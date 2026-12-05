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

OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]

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
        anchors = {
            "Πάφος": (34.776, 32.424),
            "Λεμεσός": (34.685, 33.044),
            "Λάρνακα": (34.918, 33.623),
            "Λευκωσία": (35.166, 33.366),
            "Αμμόχωστος": (35.035, 33.980),
        }
        return min(anchors.items(), key=lambda item: haversine_km(lat, lon, item[1][0], item[1][1]))[0]

    return "Λευκωσία"


def fetch_bytes(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 35) -> bytes:
    req_headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "application/json, text/html, */*;q=0.8",
        "Accept-Language": "el-GR,el;q=0.9,en;q=0.8",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_json(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 35):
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


def extract_pharmacies_from_rows(rows: list[list[str]]) -> list[dict]:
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

        district = infer_district(None, None, non_empty[0], " ".join(non_empty))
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
        try:
            raw = fetch_bytes(url)
            rows = parse_xlsx_rows(raw) if raw[:2] == b"PK" else parse_html_table_rows(raw)
            extracted = extract_pharmacies_from_rows(rows)
            print(f"[info] {urllib.parse.unquote(url).split('/')[-1]} -> {len(extracted)} rows")
            items.extend(extracted)
        except Exception as exc:
            print(f"[warn] Failed parsing {url}: {exc}")

    return items


def fetch_osm_pharmacies() -> list[dict]:
    query = """
    [out:json][timeout:30];
    (
      node["amenity"="pharmacy"](34.55,32.20,35.72,34.65);
      way["amenity"="pharmacy"](34.55,32.20,35.72,34.65);
    );
    out center tags;
    """
    payload = urllib.parse.urlencode({"data": query}).encode("utf-8")

    for endpoint in OVERPASS_ENDPOINTS:
        try:
            res = fetch_json(
                endpoint,
                data=payload,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json"
                },
                timeout=35
            )
            items = []
            for el in res.get("elements", []):
                tags = el.get("tags") or {}
                lat = el.get("lat")
                lon = el.get("lon")
                if (lat is None or lon is None) and isinstance(el.get("center"), dict):
                    lat = el["center"].get("lat")
                    lon = el["center"].get("lon")
                if lat is None or lon is None:
                    continue

                name = tags.get("name:el") or tags.get("name") or tags.get("name:en") or "Φαρμακείο"
                street = tags.get("addr:street") or ""
                housenumber = tags.get("addr:housenumber") or ""
                address = f"{street} {housenumber}".strip()
                muni = tags.get("addr:city") or tags.get("addr:suburb") or ""
                phone = tags.get("phone") or tags.get("contact:phone") or ""
                district = infer_district(float(lat), float(lon), tags.get("addr:province") or "", muni)

                items.append({
                    "name": name,
                    "address": address,
                    "address_extra": "",
                    "municipality": muni,
                    "district": district,
                    "pharmacy_phone": phone.strip(),
                    "home_phone": "",
                    "lat": float(lat),
                    "lng": float(lon),
                    "source": "osm"
                })
            print(f"[info] OSM ({endpoint}) -> {len(items)} pharmacies")
            return items
        except Exception as exc:
            print(f"[warn] Overpass endpoint {endpoint} failed: {exc}")

    return []


def fetch_nominatim_fallback() -> list[dict]:
    items: list[dict] = []
    queries = [
        ("pharmacy Limassol Cyprus", "Λεμεσός"),
        ("pharmacy Nicosia Cyprus", "Λευκωσία"),
        ("pharmacy Larnaca Cyprus", "Λάρνακα"),
        ("pharmacy Paphos Cyprus", "Πάφος"),
        ("pharmacy Paralimni Cyprus", "Αμμόχωστος"),
    ]
    for q, dist in queries:
        try:
            url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({
                "q": q,
                "format": "json",
                "addressdetails": 1,
                "limit": 50,
                "countrycodes": "cy"
            })
            results = fetch_json(url, timeout=15)
            time.sleep(1.1)
            for r in results:
                lat = float(r["lat"])
                lon = float(r["lon"])
                addr_obj = r.get("address") or {}
                name = r.get("name") or addr_obj.get("amenity") or "Φαρμακείο"
                road = addr_obj.get("road") or ""
                house = addr_obj.get("house_number") or ""
                muni = addr_obj.get("city") or addr_obj.get("town") or addr_obj.get("village") or addr_obj.get("suburb") or ""
                items.append({
                    "name": name.strip(),
                    "address": f"{road} {house}".strip(),
                    "address_extra": "",
                    "municipality": muni.strip(),
                    "district": infer_district(lat, lon, dist, muni),
                    "pharmacy_phone": "",
                    "home_phone": "",
                    "lat": lat,
                    "lng": lon,
                    "source": "nominatim"
                })
        except Exception as exc:
            print(f"[warn] Nominatim fallback failed for '{q}': {exc}")

    print(f"[info] Nominatim fallback -> {len(items)} items")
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


def geocode_missing(items: list[dict], max_lookups: int = 30) -> list[dict]:
    cache = load_cache()
    lookups = 0

    for item in items:
        if item.get("lat") is not None and item.get("lng") is not None:
            continue
        query_str = f"{item.get('address', '')}, {item.get('municipality', '')}, {item.get('district', '')}, Cyprus".strip(" ,")
        key = norm_text(query_str)
        if not key or len(key) < 6:
            continue

        if key in cache:
            coords = cache[key]
            if coords:
                item["lat"], item["lng"] = coords["lat"], coords["lng"]
            continue

        if lookups >= max_lookups:
            continue

        try:
            url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({
                "q": query_str,
                "format": "json",
                "limit": 1,
                "countrycodes": "cy"
            })
            results = fetch_json(url, timeout=15)
            lookups += 1
            time.sleep(1.1)
            if results:
                lat, lng = float(results[0]["lat"]), float(results[0]["lon"])
                cache[key] = {"lat": lat, "lng": lng}
                item["lat"], item["lng"] = lat, lng
            else:
                cache[key] = None
        except Exception:
            cache[key] = None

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
                close_dist = haversine_km(float(c_lat), float(c_lng), float(existing["lat"]), float(existing["lng"])) < 0.08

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
    osm_items = fetch_osm_pharmacies()
    if not osm_items:
        osm_items = fetch_nominatim_fallback()
    candidates.extend(osm_items)

    candidates = geocode_missing(candidates, max_lookups=30)
    unique_list = deduplicate_pharmacies(candidates)

    now_cy = datetime.now(NICOSIA_TZ)
    output = {
        "updated_at": now_cy.isoformat(),
        "count": len(unique_list),
        "pharmacies": unique_list
    }
    OUT_FILE.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ok] Wrote {len(unique_list)} unique pharmacies to {OUT_FILE}")


if __name__ == "__main__":
    main()
