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
OUT_FILE = DATA_DIR / "all_pharmacies.json"
CACHE_FILE = DATA_DIR / "geocode_cache.json"

GOV_PAGE_URL = "https://www.gov.cy/moh-phs/documents/diimereyonta-farmakeia/"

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


def fetch_bytes(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 30) -> bytes:
    req_headers = {"User-Agent": "Mozilla/5.0 (PharmCY-App/1.0)"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_json(url: str, data: bytes | None = None, headers: dict | None = None, timeout: int = 30):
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

        sheet_name = next((n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")), None)
        if not sheet_name:
            return rows

        s_root = ET.fromstring(zf.read(sheet_name))
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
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


def parse_html_or_text_table_rows(raw_bytes: bytes) -> list[list[str]]:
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
    tr_matches = re.findall(r"<tr[^>]*>(.*?)</tr>", text, flags=re.S | re.I)
    for tr in tr_matches:
        cells = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.S | re.I)
        cleaned = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).strip() for c in cells]
        if any(cleaned):
            rows.append(cleaned)
    return rows


def fetch_gov_private_pharmacies() -> list[dict]:
    items: list[dict] = []
    try:
        html = fetch_bytes(GOV_PAGE_URL).decode("utf-8", errors="ignore")
    except Exception as exc:
        print(f"[warn] Could not load gov.cy page: {exc}")
        return items

    links = re.findall(r'href=["\']([^"\']+\.(?:xlsx|xls))["\']', html, flags=re.I)
    target_links: list[str] = []
    for href in links:
        full_url = urllib.parse.urljoin(GOV_PAGE_URL, href)
        decoded = urllib.parse.unquote(full_url).lower()
        if ("ιδιωτικ" in decoded or "private" in decoded or "καταλογ" in decoded) and ("διημερευ" not in decoded):
            if full_url not in target_links:
                target_links.append(full_url)

    for url in target_links:
        try:
            raw = fetch_bytes(url)
            if url.lower().endswith(".xlsx"):
                rows = parse_xlsx_rows(raw)
            else:
                rows = parse_html_or_text_table_rows(raw)

            for r in rows:
                joined = " ".join(r).lower()
                if len(r) < 2 or any(h in joined for h in ["επαρχία", "ονοματεπώνυμο", "διεύθυνση", "τηλέφωνο", "reg. no"]):
                    continue
                district = infer_district(None, None, r[0] if len(r) > 0 else "", " ".join(r))
                name = r[1] if len(r) > 1 and len(r[1]) > 1 else r[0]
                address = r[2] if len(r) > 2 else ""
                muni = r[3] if len(r) > 3 else ""
                phone = next((cell for cell in r if re.search(r"\+?357\s*\d{6,8}|\b2\d{7}\b|\b9\d{7}\b", cell)), "")

                if name and len(name.strip()) >= 2:
                    items.append({
                        "name": name.strip(),
                        "address": address.strip(),
                        "address_extra": "",
                        "municipality": muni.strip(),
                        "district": district,
                        "pharmacy_phone": phone.strip(),
                        "home_phone": "",
                        "lat": None,
                        "lng": None,
                        "source": "gov_private"
                    })
        except Exception as exc:
            print(f"[warn] Failed parsing private pharmacies file {url}: {exc}")

    return items


def fetch_osm_pharmacies() -> list[dict]:
    query = """
    [out:json][timeout:25];
    (
      node["amenity"="pharmacy"](34.55,32.20,35.72,34.65);
      way["amenity"="pharmacy"](34.55,32.20,35.72,34.65);
    );
    out center tags;
    """
    payload = urllib.parse.urlencode({"data": query}).encode("utf-8")
    try:
        res = fetch_json(
            "https://overpass-api.de/api/interpreter",
            data=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded"}
        )
    except Exception as exc:
        print(f"[warn] Overpass fetch failed: {exc}")
        return []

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


def geocode_missing(items: list[dict], max_lookups: int = 35) -> list[dict]:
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
            results = fetch_json(url, timeout=12)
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
            for p in oncall_payload.get("pharmacies", []):
                row = dict(p)
                row["district"] = infer_district(p.get("lat"), p.get("lng"), p.get("district", ""), p.get("municipality", ""))
                row["source"] = row.get("source") or "oncall"
                candidates.append(row)
        except Exception as exc:
            print(f"[warn] Could not read {ONCALL_FILE}: {exc}")

    candidates.extend(fetch_gov_private_pharmacies())
    candidates.extend(fetch_osm_pharmacies())
    candidates = geocode_missing(candidates, max_lookups=35)
    unique_list = deduplicate_pharmacies(candidates)

    now_cy = datetime.now(NICOSIA_TZ)
    output = {
        "updated_at": now_cy.isoformat(),
        "count": len(unique_list),
        "pharmacies": unique_list
    }
    OUT_FILE.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ok] Wrote {len(unique_list)} pharmacies to {OUT_FILE}")


if __name__ == "__main__":
    main()
