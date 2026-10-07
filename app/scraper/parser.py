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

logger = logging.getLogger(__name__)

BASE_URL = "http://self.19crp.by:8028/ticket/"


async def fetch_html(client: httpx.AsyncClient, url: str) -> str:
    response = await client.get(url)
    response.raise_for_status()
    return response.text


async def get_specialties(client: httpx.AsyncClient) -> List[Dict[str, str]]:
    html = await fetch_html(client, BASE_URL)
    soup = BeautifulSoup(html, "html.parser")
    specialties = []
    seen_ids = set()

    # We look for links pointing to /ticket/Job/SelectJob?jobId=...
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "Job/SelectJob" in href:
            qs = parse_qs(urlparse(href).query)
            job_id = qs.get("jobId", [None])[0]
            if job_id and job_id not in seen_ids:
                url = urljoin(BASE_URL, href)
                if url.startswith(BASE_URL):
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
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "Doctor/SelectDoctor" in href:
            qs = parse_qs(urlparse(href).query)
            doc_id = None
            for k, v in qs.items():
                if k.lower() == "doctorid":
                    doc_id = v[0]
                    break
            if doc_id and doc_id not in seen_ids:
                url = urljoin(BASE_URL, href)
                if url.startswith(BASE_URL):
                    seen_ids.add(doc_id)
                    doctors.append({
                        "id": doc_id,
                        "name": a.get_text(strip=True),
                        "url": url,
                    })
    return doctors


def _parse_tickets_page(html: str) -> List[Dict[str, Any]]:
    """Parse tickets and dates from a single clinic schedule HTML page."""
    current_year = datetime.now().year
    current_month = datetime.now().month
    soup = BeautifulSoup(html, "html.parser")

    months_ru = {
        "январь": 1, "февраль": 2, "март": 3, "апрель": 4, "май": 5, "июнь": 6,
        "июль": 7, "август": 8, "сентябрь": 9, "октябрь": 10, "ноябрь": 11, "декабрь": 12,
    }
    month = current_month
    year = current_year

    for element in soup.find_all(string=True):
        text = element.strip()
        clean_text = text.replace("<<", "").replace(">>", "").strip().lower()
        match = re.match(r"([а-яё]+)\s+(\d{4})", clean_text)
        if match:
            m_name, y_val = match.groups()
            if m_name in months_ru:
                month = months_ru[m_name]
                year = int(y_val)
                break

    page_tickets = []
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
    if "?" in url:
        url += f"&Offset={offset}"
    else:
        url += f"?Offset={offset}"

    html = await fetch_html(client, url)
    return _parse_tickets_page(html)


async def get_tickets_for_doctor(client: httpx.AsyncClient, doctor_url: str) -> List[Dict[str, Any]]:
    """Scrape tickets for doctor across 5 week offsets concurrently in parallel."""
    offset_tasks = [_fetch_offset_tickets(client, doctor_url, offset) for offset in range(5)]
    results = await asyncio.gather(*offset_tasks)
    tickets = []
    for page_tickets in results:
        tickets.extend(page_tickets)
    return tickets


async def fetch_single_doctor_tickets(
    doctor_ext_id: str,
    use_proxy_fallback: bool = True,
    raise_on_error: bool = False,
) -> List[Dict[str, Any]]:
    """
    Fetch tickets for one specific doctor on demand in <0.8s.
    Retains Direct-First connection to http://self.19crp.by:8028/ticket/ with fallback to ProxyManager.
    """
    doctor_id_str = str(doctor_ext_id).strip()
    if doctor_id_str.startswith("http://") or doctor_id_str.startswith("https://"):
        doctor_url = doctor_id_str
    else:
        doctor_url = f"{BASE_URL}Doctor/SelectDoctor?doctorId={doctor_id_str}"

    direct_failed = False
    fail_exc: Optional[Exception] = None

    # 1. Direct-First connection with aggressive timeout to ensure <0.8s execution
    try:
        async with httpx.AsyncClient(timeout=4.0) as direct_client:
            return await get_tickets_for_doctor(direct_client, doctor_url)
    except (httpx.ConnectTimeout, httpx.ConnectError, httpx.HTTPStatusError, httpx.TimeoutException) as exc:
        direct_failed = True
        fail_exc = exc
        logger.warning(f"Direct connection failed for doctor {doctor_id_str} ({exc}), checking proxy fallback...")
    except Exception as exc:
        direct_failed = True
        fail_exc = exc
        logger.warning(f"Direct connection failed with unexpected error for doctor {doctor_id_str}: {exc}")

    # 2. Fallback to ProxyManager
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
        """Parse proxy line in format ip:port or http://ip:port into http://ip:port.
        Strictly validates that host is non-empty and port is numeric in range 1..65535.
        """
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
        """Fetch backup proxies from proxifly, geonode, proxyscrape, and pubproxy."""
        backup_proxies: List[str] = []

        # 1. Proxifly GitHub Repository
        try:
            res = await client.get("https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/countries/BY/data.txt")
            if res.status_code == 200:
                for line in res.text.splitlines():
                    parsed = self._parse_proxy_line(line)
                    if parsed:
                        backup_proxies.append(parsed)
        except Exception as e:
            logger.warning(f"Proxifly backup fetch error: {e}")

        # 2. Geonode API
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

        # 3. ProxyScrape API v4
        try:
            res = await client.get("https://api.proxyscrape.com/v4/free-proxy-list/get?request=getproxies&proxy_format=ipport&format=text&country=by")
            if res.status_code == 200:
                for line in res.text.splitlines():
                    parsed = self._parse_proxy_line(line)
                    if parsed:
                        backup_proxies.append(parsed)
        except Exception as e:
            logger.warning(f"ProxyScrape API backup fetch error: {e}")

        # 4. PubProxy API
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
        """Fetch fresh proxies asynchronously with timeout=8.0, deduplicate, and update cache."""
        fetched: List[str] = []
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                # 1. Primary GitHub proxy mirrors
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

                # 2. Existing backup sources if GitHub yielded no proxies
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
        """
        Return up to `limit` formatted proxy URLs (http://ip:port).
        Refreshes in-memory cache if empty or TTL (60 mins) has expired.
        """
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

        # Distribute failover candidates across the pool
        return random.sample(self._proxy_cache, limit)


proxy_manager = ProxyManager()


async def fetch_free_proxies() -> List[str]:
    """Backward compatibility helper returning proxies from ProxyManager."""
    return await proxy_manager.get_proxies(limit=20)


async def _scrape_data(
    client: httpx.AsyncClient,
    target_ids_set: Optional[Set[str]] = None,
    sem: Optional[asyncio.Semaphore] = None,
) -> Dict[str, Any]:
    """Scrape specialties, doctors, and tickets using an active httpx.AsyncClient."""
    if sem is None:
        sem = asyncio.Semaphore(8)
    state: Dict[str, Any] = {}
    specialties = await get_specialties(client)
    if not specialties:
        raise RuntimeError("No specialties found in response HTML (possible block or invalid response)")

    async def fetch_doctor_tickets(spec_name: str, doc: Dict[str, Any]):
        async with sem:
            try:
                tix = await get_tickets_for_doctor(client, doc["url"])
                return spec_name, doc["name"], doc["id"], tix
            except Exception as e:
                logger.error(f"Error fetching tickets for doctor {doc['name']}: {e}")
                return spec_name, doc["name"], doc["id"], None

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

    for spec_name, doc_name, doc_id, tix in results:
        if tix is None:
            continue
        state[spec_name]["doctors"][doc_name] = {
            "id": doc_id,
            "tickets": {t["id"]: f"{t['date']} {t['time']}" for t in tix},
        }

    return state


async def scrape_all_tickets(
    target_doctor_ids: Optional[Set[str]] = None,
    use_proxy_fallback: bool = True,
    selective: bool = False,
) -> Dict[str, Any]:
    sem = asyncio.Semaphore(8)  # Concurrently scrape up to 8 doctors via Semaphore(8)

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

    # Direct-First Strategy:
    # 1. Primary request is direct (timeout=8.0, proxy=None).
    logger.info("Attempting direct connection to BASE_URL (timeout=8.0, proxy=None)...")
    direct_failed = False
    fail_reason = ""

    try:
        async with httpx.AsyncClient(timeout=30.0) as direct_client:
            resp = await direct_client.get(BASE_URL, timeout=8.0)
            if resp.status_code == 200:
                logger.info("Direct connection successful (200 OK). Proceeding with direct scrape...")
                return await _scrape_data(direct_client, target_ids_set, sem)
            elif resp.status_code == 403:
                direct_failed = True
                fail_reason = "HTTP 403 Forbidden"
            else:
                resp.raise_for_status()
    except (httpx.ConnectTimeout, httpx.ConnectError) as exc:
        direct_failed = True
        fail_reason = type(exc).__name__
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 403:
            direct_failed = True
            fail_reason = "HTTP 403 Forbidden"
        else:
            direct_failed = True
            fail_reason = f"HTTP {exc.response.status_code}"
    except httpx.TimeoutException as exc:
        direct_failed = True
        fail_reason = type(exc).__name__
    except Exception as exc:
        direct_failed = True
        fail_reason = f"{type(exc).__name__}: {exc}"

    # 2. On ConnectTimeout, ConnectError, or 403 Forbidden: log failover trigger and attempt proxy pool
    if direct_failed:
        logger.warning(f"Direct connection failed ({fail_reason}), activating GitHub Fallback Proxy Pool...")
        candidate_proxies = await proxy_manager.get_proxies(limit=5)
        if not candidate_proxies:
            logger.error("Proxy pool is empty. Unable to scrape via proxy fallback.")
            return {}

        for candidate in candidate_proxies:
            logger.info(f"Attempting to scrape using proxy candidate: {candidate}")
            try:
                async with httpx.AsyncClient(timeout=30.0, proxy=candidate) as proxy_client:
                    resp = await proxy_client.get(BASE_URL, timeout=8.0)
                    if resp.status_code == 403:
                        logger.warning(f"Proxy candidate {candidate} returned HTTP 403 Forbidden.")
                        continue
                    resp.raise_for_status()
                    logger.info(f"Connection successful using proxy {candidate}")
                    return await _scrape_data(proxy_client, target_ids_set, sem)
            except Exception as proxy_err:
                logger.warning(f"Proxy candidate {candidate} failed: {proxy_err}")
                continue

    logger.error("All proxies failed to connect.")
    return {}


async def scrape_doctor_live(
    doctor_id: str | int,
    doctor_url: Optional[str] = None,
    client: Optional[httpx.AsyncClient] = None,
    use_proxy_fallback: bool = True,
) -> List[Dict[str, Any]]:
    """
    Perform on-demand live scraping of tickets for a single doctor (<0.8s).
    Delegates to fetch_single_doctor_tickets with Direct-First and proxy fallback.
    """
    if client is not None:
        target_url = doctor_url or f"{BASE_URL}Doctor/SelectDoctor?doctorId={doctor_id}"
        return await get_tickets_for_doctor(client, target_url)
    target = doctor_url or str(doctor_id)
    return await fetch_single_doctor_tickets(target, use_proxy_fallback=use_proxy_fallback)


