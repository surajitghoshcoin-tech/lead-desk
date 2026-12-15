import asyncio
import ipaddress
import socket
import time
from html.parser import HTMLParser

import httpx


class Metadata(HTMLParser):
    viewport = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if (tag == "meta" and (attrs.get("name") or "").lower() == "viewport"
                and (attrs.get("content") or "").strip()):
            self.viewport = True


async def public_address(host, port):
    records = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    )
    addresses = list(dict.fromkeys(row[4][0] for row in records))
    if not addresses or any(
        not ipaddress.ip_address(address).is_global or ipaddress.ip_address(address).is_multicast
        for address in addresses
    ):
        raise ValueError("The audit only accepts public websites.")
    return addresses[0]


async def check(client, website, scheme, resolve):
    started = time.perf_counter()
    result = {"status": None, "latency_ms": None, "viewport": None, "final_url": None}
    try:
        async with asyncio.timeout(4):
            url = httpx.URL(website).copy_with(scheme=scheme)
            for _ in range(4):
                if (url.scheme not in {"http", "https"} or not url.host or url.userinfo
                        or url.port is not None):
                    raise ValueError("Unsupported website URL.")
                address = await resolve(url.host, 443 if url.scheme == "https" else 80)
                target = url.copy_with(host=address)
                async with client.stream(
                    "GET", target, headers={"Host": url.netloc.decode()},
                    extensions={"sni_hostname": url.host},
                ) as response:
                    if response.is_redirect and response.headers.get("location"):
                        url = url.join(response.headers["location"])
                        continue
                    result.update(status=response.status_code, final_url=str(url),
                                  latency_ms=round((time.perf_counter() - started) * 1000))
                    if response.is_success and "text/html" in response.headers.get("content-type", "").lower():
                        parser = Metadata()
                        head = bytearray()
                        async for chunk in response.aiter_bytes(chunk_size=8192):
                            head.extend(chunk)
                            if len(head) >= 131072 or b"</head" in head.lower():
                                break
                        parser.feed(head.decode("utf-8", errors="replace"))
                        result["viewport"] = parser.viewport
                    return result
            result["error"] = "Too many redirects"
    except (httpx.HTTPError, ValueError, OSError, TimeoutError):
        result["error"] = "Unavailable or unsupported public URL"
    return result


async def audit_website(website, *, transport=None, resolve=public_address):
    if not website:
        return {"missing": True, "findings": ["No website URL was supplied."]}
    if "://" not in website:
        website = "https://" + website
    if website.split("://", 1)[0].lower() not in {"http", "https"}:
        return {"missing": False, "findings": ["The supplied URL uses an unsupported scheme."]}
    async def run(scheme):
        # A separate connection pool keeps TLS SNI bound to each request's hostname.
        async with httpx.AsyncClient(transport=transport, trust_env=False,
                                     limits=httpx.Limits(max_keepalive_connections=0)) as client:
            return await check(client, website, scheme, resolve)

    https, http = await asyncio.gather(run("https"), run("http"))
    findings = []
    for scheme, result in (("HTTPS", https), ("HTTP", http)):
        if result["status"] is None:
            findings.append(f"{scheme} check could not complete.")
            continue
        protocol = httpx.URL(result["final_url"]).scheme.upper()
        findings.append(f"{scheme} ended over {protocol} with HTTP {result['status']} in {result['latency_ms']} ms.")
        if result["viewport"] is False:
            findings.append(f"No mobile viewport tag was detected in the {scheme} response sample.")
        elif result["viewport"] is True:
            findings.append(f"A mobile viewport tag was detected in the {scheme} response sample.")
    return {"missing": False, "https": https, "http": http, "findings": findings}

