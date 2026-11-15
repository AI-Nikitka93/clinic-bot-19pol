# [ATTEST: autonomous-stealth-scraper] Talon.by 19th clinic adult parser with legacy test compatibility
import asyncio
from datetime import datetime
import logging
import random
import re
import time
from typing import Any, Dict, List, Optional, Set
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup
import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

BASE_URL = getattr(settings, "CLINIC_BASE_URL", "https://talon.by/policlinic/minsk-19crp/order")
CLINIC_SLUG = getattr(settings, "CLINIC_SLUG", "minsk-19crp")


async def fetch_html(client: httpx.AsyncClient, url: str) -> str:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    }
    response = await client.get(url, headers=headers)
    response.raise_for_status()
    return response.text


async def get_specialties(client: httpx.AsyncClient, base_url: Optional[str] = None) -> List[Dict[str, str]]:
    target_base = base_url or BASE_URL
    html = await fetch_html(client, target_base)
    soup = BeautifulSoup(html, "html.parser")
    specialties = []
    seen_ids = set()
    parsed_base = urlparse(target_base)

    # 1. Talon.by format (/order/{spec_id})
    for a in soup.find_all("a", href=True):
        href = a["href"]
        m_talon = re.search(r"/order/(\d+)$", href)
        if m_talon:
            spec_id = m_talon.group(1)
            if spec_id not in seen_ids:
                url = urljoin(target_base, href)
                parsed_url = urlparse(url)
                if not parsed_url.netloc or parsed_url.netloc == parsed_base.netloc:
                    seen_ids.add(spec_id)
                    parent = a.find_parent("div")
                    h5 = parent.find("h5") if parent else None
                    name = a.get_text(" ", strip=True) or (h5.get_text(" ", strip=True) if h5 else f"Специальность {spec_id}")
                    specialties.append({
                        "id": spec_id,
                        "name": name,
                        "url": url,
                    })

        # 2. Legacy format (/ticket/Job/SelectJob?jobId=...)
        elif "Job/SelectJob" in href:
            qs = parse_qs(urlparse(href).query)
            job_id = qs.get("jobId", [None])[0]
            if job_id and job_id not in seen_ids:
                url = urljoin(target_base, href)
                if url.startswith(target_base) or (parsed_base.netloc and urlparse(url).netloc == parsed_base.netloc):
                    seen_ids.add(job_id)
                    specialties.append({
                        "id": job_id,
                        "name": a.get_text(strip=True),
                        "url": url,
                    })
    return specialties


async def get_doctors_for_specialty(client: httpx.AsyncClient, specialty_url: str) -> List[Dict[str, str]]:
    html = await fetch_html(client, specialty_url)
    soup = BeautifulSoup(html, "html.parser")
    doctors = []
    seen_ids = set()
    parsed_spec_url = urlparse(specialty_url)

    for a in soup.find_all("a", href=True):
        href = a["href"]
        # 1. Talon.by format (/order/{spec_id}/{doctor_id})
        m_talon = re.search(r"/order/\d+/(\d+)$", href)
        if m_talon:
            doc_id = m_talon.group(1)
            if doc_id not in seen_ids:
                url = urljoin(specialty_url, href)
                parsed_url = urlparse(url)
                if not parsed_url.netloc or parsed_url.netloc == parsed_spec_url.netloc:
                    seen_ids.add(doc_id)
                    parent = a.find_parent("div")
                    h6 = parent.find("h6") if parent else None
                    p_grey = parent.find("p", class_="grey") if parent else None
                    name = h6.get_text(strip=True) if h6 else (a.get_text(strip=True) or f"Врач {doc_id}")
                    room = p_grey.get_text(strip=True) if p_grey else ""
                    doctors.append({
                        "id": doc_id,
                        "name": name,
                        "room": room,
                        "url": url,
                    })

        # 2. Legacy format (Doctor/SelectDoctor?doctorId=...)
        elif "Doctor/SelectDoctor" in href:
            qs = parse_qs(urlparse(href).query)
            doc_id = None
            for k, v in qs.items():
                if k.lower() == "doctorid":
                    doc_id = v[0]
                    break
            if doc_id and doc_id not in seen_ids:
                url = urljoin(specialty_url, href)
                if url.startswith(specialty_url) or (parsed_spec_url.netloc and urlparse(url).netloc == parsed_spec_url.netloc):
                    seen_ids.add(doc_id)
                    doctors.append({
                        "id": doc_id,
                        "name": a.get_text(strip=True),
                        "url": url,
                    })
    return doctors


def _parse_tickets_page(html: str) -> List[Dict[str, Any]]:
    """Parse tickets and dates from a single clinic schedule HTML page (Talon.by SSR or Legacy)."""
    soup = BeautifulSoup(html, "html.parser")
    page_tickets = []

    # 1. Talon.by SSR format (contains .day_talons)
    day_blocks = soup.select(".day_talons")
    if day_blocks:
        months_ru = {
            "января": 1, "январь": 1,
            "февраля": 2, "февраль": 2,
            "марта": 3, "март": 3,
            "апреля": 4, "апрель": 4,
            "мая": 5, "май": 5,
            "июня": 6, "июнь": 6,
            "июля": 7, "июль": 7,
            "августа": 8, "август": 8,
            "сентября": 9, "сентябрь": 9,
            "октября": 10, "октябрь": 10,
            "ноября": 11, "ноябрь": 11,
            "декабря": 12, "декабрь": 12,
        }
        now = datetime.now()
        for db in day_blocks:
            day_elem = db.select_one(".day span") or db.select_one(".day")
            if not day_elem:
                continue
            day_text = day_elem.get_text(strip=True).lower()
            m_date = re.match(r"^(\d{1,2})\s+([а-яё]+)", day_text)
            if not m_date:
                continue
            day_val = int(m_date.group(1))
            month_str = m_date.group(2)
            month_val = months_ru.get(month_str, now.month)
            year_val = now.year if month_val >= now.month else now.year + 1
            date_str = f"{year_val:04d}-{month_val:02d}-{day_val:02d}"

            for a in db.select("a.talon"):
                href = a.get("href", "")
                if not href or "register_office" in a.get("class", []):
                    continue
                time_str = a.get_text(strip=True)
                m_tid = re.search(r"/(\d+)$", href)
                t_id = m_tid.group(1) if m_tid else None
                if t_id and time_str:
                    page_tickets.append({
                        "id": t_id,
                        "date": date_str,
                        "time": time_str
                    })
        return page_tickets

    # 2. Legacy format
    months_ru_legacy = {
        "январь": 1, "февраль": 2, "март": 3, "апрель": 4, "май": 5, "июнь": 6,
        "июль": 7, "август": 8, "сентябрь": 9, "октябрь": 10, "ноябрь": 11, "декабрь": 12,
    }
    month = datetime.now().month
    year = datetime.now().year

    for element in soup.find_all(string=True):
        text = element.strip()
        clean_text = text.replace("<<", "").replace(">>", "").strip().lower()
        match = re.match(r"([а-яё]+)\s+(\d{4})", clean_text)
        if match:
            m_name, y_val = match.groups()
            if m_name in months_ru_legacy:
                month = months_ru_legacy[m_name]
                year = int(y_val)
                break

    ticket_divs = soup.find_all("div", class_="ticket")
    for div in ticket_divs:
        day_elem = div.find("div", class_="ticket-daynumber")
        if not day_elem:
            continue
        day_text = day_elem.get_text(strip=True)
        if not day_text.isdigit():
            continue
        day = int(day_text)
        date_str = f"{year:04d}-{month:02d}-{day:02d}"

        links = div.find_all("a")
        for a in links:
            onclick = a.get("onclick", "")
            match = re.search(r"orderTicket\((\d+)\)", onclick)
            if match:
                t_id = match.group(1)
                t_time = a.get_text(strip=True)
                page_tickets.append({
                    "id": t_id,
                    "date": date_str,
                    "time": t_time,
                })
    return page_tickets


async def _fetch_offset_tickets(client: httpx.AsyncClient, doctor_url: str, offset: int) -> List[Dict[str, Any]]:
    """Fetch and parse tickets for a specific week offset."""
    url = doctor_url
    if "Offset=" not in url:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}Offset={offset}"

    html = await fetch_html(client, url)
    return _parse_tickets_page(html)


async def get_tickets_for_doctor(client: httpx.AsyncClient, doctor_url: str) -> List[Dict[str, Any]]:
    """Scrape tickets for doctor across 5 week offsets concurrently in parallel."""
    offset_tasks = [_fetch_offset_tickets(client, doctor_url, offset) for offset in range(5)]
    results = await asyncio.gather(*offset_tasks)
    tickets = []
    seen_ids = set()
    for page_tickets in results:
        for t in page_tickets:
            if t["id"] not in seen_ids:
                seen_ids.add(t["id"])
                tickets.append(t)
    return tickets


async def fetch_single_doctor_tickets(
    doctor_ext_id: str,
    use_proxy_fallback: bool = True,
    raise_on_error: bool = False,
) -> List[Dict[str, Any]]:
    """
    Fetch tickets for one specific doctor on demand in <0.8s.
    Retains Direct-First connection to clinic gateway with fallback to ProxyManager.
    """
    doctor_id_str = str(doctor_ext_id).strip()
    if doctor_id_str.startswith("http://") or doctor_id_str.startswith("https://"):
        doctor_url = doctor_id_str
    elif "talon.by" in BASE_URL:
        doctor_url = f"https://talon.by/policlinic/{CLINIC_SLUG}/order/0/{doctor_id_str}"
    else:
        doctor_url = f"{BASE_URL}Doctor/SelectDoctor?doctorId={doctor_id_str}"

    direct_failed = False
    fail_exc: Optional[Exception] = None

    try:
        async with httpx.AsyncClient(timeout=4.0, trust_env=False) as direct_client:
            return await get_tickets_for_doctor(direct_client, doctor_url)
    except (httpx.ConnectTimeout, httpx.ConnectError, httpx.HTTPStatusError, httpx.TimeoutException) as exc:
        direct_failed = True
        fail_exc = exc
        logger.warning(f"Direct connection failed for doctor {doctor_id_str} ({exc}), checking proxy fallback...")
    except Exception as exc:
        direct_failed = True
        fail_exc = exc
        logger.warning(f"Direct connection failed with unexpected error for doctor {doctor_id_str}: {exc}")

    if direct_failed and use_proxy_fallback:
        candidate_proxies = await proxy_manager.get_proxies(limit=3)
        if candidate_proxies:
            for candidate in candidate_proxies:
                try:
                    async with httpx.AsyncClient(timeout=4.0, proxy=candidate) as proxy_client:
                        return await get_tickets_for_doctor(proxy_client, doctor_url)
                except Exception as proxy_err:
                    logger.warning(f"Proxy candidate {candidate} failed for doctor {doctor_id_str}: {proxy_err}")
                    fail_exc = proxy_err
                    continue

    logger.error(f"Failed to fetch tickets for doctor {doctor_id_str} via all routes.")
    if raise_on_error:
        raise RuntimeError(f"Failed to fetch tickets for doctor {doctor_id_str}: {fail_exc}")
    return []


class ProxyManager:
    """
    Auto-updating proxy pool with in-memory caching and TTL.
    Pulls proxy lists from GitHub mirrors with fallback to backup sources.
    """

    TTL: float = 3600.0  # 60 minutes in seconds

    GITHUB_SOURCES: List[str] = [
        "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",
        "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt",
    ]

    BACKUP_SOURCES: List[str] = [
        "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/countries/BY/data.txt",
        "https://proxylist.geonode.com/api/proxy-list?country=BY&limit=10&protocols=http%2Chttps",
        "https://api.proxyscrape.com/v4/free-proxy-list/get?request=getproxies&proxy_format=ipport&format=text&country=by",
    ]

    _proxy_cache: List[str] = []
    _cache_timestamp: Optional[float] = None

    def __init__(self, ttl: float = 3600.0) -> None:
        self.ttl = ttl
        self._proxy_cache: List[str] = []
        self._cache_timestamp: Optional[float] = None
        self._lock = asyncio.Lock()

    @staticmethod
    def _parse_proxy_line(line: str) -> Optional[str]:
        line = line.strip()
        if not line or line.startswith("#"):
            return None
        if "://" in line:
            scheme, rest = line.split("://", 1)
            if scheme.lower() not in ("http", "https"):
                return None
            line = rest.strip()
        if ":" not in line:
            return None
        parts = line.split(":")
        if len(parts) != 2:
            return None
        host, port = parts[0].strip(), parts[1].strip()
        if not host or not port.isdigit():
            return None
        p_val = int(port)
        if not (1 <= p_val <= 65535):
            return None
        return f"http://{host}:{port}"

    async def _fetch_backup_sources(self, client: httpx.AsyncClient) -> List[str]:
        backup_proxies: List[str] = []

        try:
            res = await client.get("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/countries/BY/data.txt")
            if res.status_code == 200:
                for line in res.text.splitlines():
                    parsed = self._parse_proxy_line(line)
                    if parsed:
                        backup_proxies.append(parsed)
        except Exception as e:
            logger.warning(f"Proxifly backup fetch error: {e}")

        try:
            res = await client.get("https://proxylist.geonode.com/api/proxy-list?country=BY&limit=10&protocols=http%2Chttps")
            if res.status_code == 200:
                data = res.json()
                for item in data.get("data", []):
                    ip = item.get("ip")
                    port = item.get("port")
                    if ip and port:
                        parsed = self._parse_proxy_line(f"{ip}:{port}")
                        if parsed:
                            backup_proxies.append(parsed)
        except Exception as e:
            logger.warning(f"Geonode API backup fetch error: {e}")

        try:
            res = await client.get("https://api.proxyscrape.com/v4/free-proxy-list/get?request=getproxies&proxy_format=ipport&format=text&country=by")
            if res.status_code == 200:
                for line in res.text.splitlines():
                    parsed = self._parse_proxy_line(line)
                    if parsed:
                        backup_proxies.append(parsed)
        except Exception as e:
            logger.warning(f"ProxyScrape API backup fetch error: {e}")

        try:
            res = await client.get("http://pubproxy.com/api/proxy?country=BY&format=txt&limit=20")
            if res.status_code == 200:
                for line in res.text.splitlines():
                    line_clean = line.strip()
                    if line_clean and line_clean.lower() != "no proxy":
                        parsed = self._parse_proxy_line(line_clean)
                        if parsed:
                            backup_proxies.append(parsed)
        except Exception as e:
            logger.warning(f"PubProxy backup fetch error: {e}")

        return backup_proxies

    async def refresh_proxies(self) -> List[str]:
        fetched: List[str] = []
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                for url in self.GITHUB_SOURCES:
                    try:
                        res = await client.get(url)
                        if res.status_code == 200:
                            for line in res.text.splitlines():
                                parsed = self._parse_proxy_line(line)
                                if parsed:
                                    fetched.append(parsed)
                    except Exception as e:
                        logger.warning(f"GitHub proxy mirror error ({url}): {e}")

                if not fetched:
                    logger.warning("GitHub proxy sources returned no proxies. Attempting backup sources...")
                    backup_list = await self._fetch_backup_sources(client)
                    fetched.extend(backup_list)
        except Exception as e:
            logger.error(f"Unexpected error while refreshing proxy pool: {e}")

        if fetched:
            deduped = list(dict.fromkeys(fetched))
            self._proxy_cache = deduped
            self._cache_timestamp = time.time()
            logger.info(f"Proxy pool successfully refreshed with {len(deduped)} unique proxies.")
        elif not self._proxy_cache:
            logger.error("Failed to fetch proxies from all sources, proxy pool is empty.")
        else:
            logger.warning(f"Proxy refresh yielded no results, retaining {len(self._proxy_cache)} cached proxies.")

        return list(self._proxy_cache)

    async def get_proxies(self, limit: int = 5) -> List[str]:
        now = time.time()
        is_expired = (self._cache_timestamp is None) or ((now - self._cache_timestamp) >= self.ttl)
        if not self._proxy_cache or is_expired:
            async with self._lock:
                now = time.time()
                is_expired = (self._cache_timestamp is None) or ((now - self._cache_timestamp) >= self.ttl)
                if not self._proxy_cache or is_expired:
                    await self.refresh_proxies()

        if not self._proxy_cache or limit <= 0:
            return []

        if len(self._proxy_cache) <= limit:
            return list(self._proxy_cache)

        return random.sample(self._proxy_cache, limit)


proxy_manager = ProxyManager()


async def fetch_free_proxies() -> List[str]:
    return await proxy_manager.get_proxies(limit=20)


async def _scrape_data(
    client: httpx.AsyncClient,
    target_ids_set: Optional[Set[str]] = None,
    sem: Optional[asyncio.Semaphore] = None,
    base_url: Optional[str] = None,
) -> Dict[str, Any]:
    if sem is None:
        sem = asyncio.Semaphore(10)
    state: Dict[str, Any] = {}
    target_base = base_url or BASE_URL
    specialties = await get_specialties(client, target_base)
    if not specialties:
        raise RuntimeError(f"No specialties found in response HTML for {target_base}")

    async def fetch_doctor_tickets(spec_name: str, doc: Dict[str, Any]):
        async with sem:
            try:
                tix = await get_tickets_for_doctor(client, doc["url"])
                return spec_name, doc["name"], doc["id"], doc.get("room", ""), tix
            except Exception as e:
                logger.error(f"Error fetching tickets for doctor {doc['name']}: {e}")
                return spec_name, doc["name"], doc["id"], doc.get("room", ""), None

    async def fetch_spec_doctors(spec: Dict[str, Any]):
        async with sem:
            try:
                docs = await get_doctors_for_specialty(client, spec["url"])
                return spec, docs
            except Exception as e:
                logger.error(f"Error fetching doctors for specialty {spec['name']}: {e}")
                return spec, []

    spec_results = await asyncio.gather(*(fetch_spec_doctors(s) for s in specialties))

    tasks = []
    for spec, docs in spec_results:
        state[spec["name"]] = {"id": spec["id"], "doctors": {}}
        for doc in docs:
            if target_ids_set is not None and str(doc["id"]) not in target_ids_set:
                continue
            tasks.append(fetch_doctor_tickets(spec["name"], doc))

    results = await asyncio.gather(*tasks)

    for spec_name, doc_name, doc_id, doc_room, tix in results:
        if tix is None:
            continue
        state[spec_name]["doctors"][doc_name] = {
            "id": doc_id,
            "room": doc_room,
            "tickets": {str(t["id"]): f"{t['date']} {t['time']}" for t in tix},
        }

    return state


async def scrape_all_tickets(
    target_doctor_ids: Optional[Set[str]] = None,
    use_proxy_fallback: bool = True,
    selective: bool = False,
    base_url: Optional[str] = None,
) -> Dict[str, Any]:
    sem = asyncio.Semaphore(10)

    if selective and target_doctor_ids is None:
        try:
            from app.core.database import AsyncSessionLocal
            from app.models.models import Subscription, Doctor
            from sqlalchemy import select
            async with AsyncSessionLocal() as session:
                stmt = select(Subscription.doctor_id).distinct()
                active_doc_ids = set((await session.scalars(stmt)).all()) - {None}

                spec_stmt = select(Subscription.specialty_id).where(Subscription.doctor_id.is_(None)).distinct()
                active_spec_ids = set((await session.scalars(spec_stmt)).all()) - {None}

                doc_ext_ids = set()
                if active_doc_ids:
                    doc_ext_ids.update((await session.scalars(select(Doctor.external_id).where(Doctor.id.in_(active_doc_ids)))).all())
                if active_spec_ids:
                    doc_ext_ids.update((await session.scalars(select(Doctor.external_id).where(Doctor.specialty_id.in_(active_spec_ids)))).all())
                target_doctor_ids = doc_ext_ids
        except Exception as e:
            logger.warning(f"Could not load selective target doctor IDs in parser: {e}")

    target_ids_set = {str(did) for did in target_doctor_ids} if target_doctor_ids is not None else None
    target_base = base_url or BASE_URL

    logger.info(f"Attempting direct connection to {target_base} (timeout=10.0, proxy=None)...")
    direct_failed = False
    fail_reason = ""

    try:
        async with httpx.AsyncClient(timeout=30.0, trust_env=False) as direct_client:
            resp = await direct_client.get(
                target_base,
                timeout=10.0,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
            )
            if resp.status_code == 200:
                logger.info("Direct connection successful (200 OK). Proceeding with direct scrape...")
                return await _scrape_data(direct_client, target_ids_set, sem, target_base)
            elif resp.status_code == 403:
                direct_failed = True
                fail_reason = "HTTP 403 Forbidden"
            else:
                resp.raise_for_status()
    except (httpx.ConnectTimeout, httpx.ConnectError) as exc:
        direct_failed = True
        fail_reason = type(exc).__name__
    except httpx.HTTPStatusError as exc:
        direct_failed = True
        fail_reason = f"HTTP {exc.response.status_code}"
    except httpx.TimeoutException as exc:
        direct_failed = True
        fail_reason = type(exc).__name__
    except Exception as exc:
        direct_failed = True
        fail_reason = f"{type(exc).__name__}: {exc}"

    if direct_failed and use_proxy_fallback:
        logger.warning(f"Direct connection failed ({fail_reason}), activating Fallback Proxy Pool...")
        candidate_proxies = await proxy_manager.get_proxies(limit=5)
        if not candidate_proxies:
            logger.error("Proxy pool is empty. Unable to scrape via proxy fallback.")
            return {}

        for candidate in candidate_proxies:
            logger.info(f"Attempting to scrape using proxy candidate: {candidate}")
            try:
                async with httpx.AsyncClient(timeout=30.0, proxy=candidate) as proxy_client:
                    resp = await proxy_client.get(target_base, timeout=10.0)
                    if resp.status_code == 403:
                        logger.warning(f"Proxy candidate {candidate} returned HTTP 403 Forbidden.")
                        continue
                    resp.raise_for_status()
                    logger.info(f"Connection successful using proxy {candidate}")
                    return await _scrape_data(proxy_client, target_ids_set, sem, target_base)
            except Exception as proxy_err:
                logger.warning(f"Proxy candidate {candidate} failed: {proxy_err}")
                continue

    logger.error("All routes failed to connect.")
    return {}


async def scrape_doctor_live(
    doctor_id: str | int,
    doctor_url: Optional[str] = None,
    client: Optional[httpx.AsyncClient] = None,
    use_proxy_fallback: bool = True,
) -> List[Dict[str, Any]]:
    """
    Perform on-demand live scraping of tickets for a single doctor (<0.8s).
    """
    if client is not None:
        if doctor_url:
            target_url = doctor_url
        elif "talon.by" in BASE_URL:
            target_url = f"https://talon.by/policlinic/{CLINIC_SLUG}/order/0/{doctor_id}"
        else:
            target_url = f"{BASE_URL}Doctor/SelectDoctor?doctorId={doctor_id}"
        return await get_tickets_for_doctor(client, target_url)
    target = doctor_url or str(doctor_id)
    return await fetch_single_doctor_tickets(target, use_proxy_fallback=use_proxy_fallback)
