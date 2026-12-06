"""Authorized feed connector: only downloads CSV when user sets private GitHub Secrets.
No TradingView web scraping. Keeps raw data out of the public git repository.
"""
import os
import sys
import urllib.parse
import urllib.request
from pathlib import Path


def main():
    url = os.getenv("RH_DATA_URL", "").strip()
    token = os.getenv("RH_DATA_TOKEN", "").strip()
    destination = Path(os.getenv("RH_CSV_PATH", ".rh-private/data.csv"))
    if not url:
        print("SKIP: RH_DATA_URL has not been configured; no live historical feed claimed.")
        return 0
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("RH_DATA_URL must be an authorized HTTPS endpoint without inline credentials")
    headers = {"User-Agent": "RH-Daytrade-Research/1.0"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=35) as response:
        if urllib.parse.urlparse(response.geturl()).scheme != "https":
            raise ValueError("HTTPS redirect downgrade blocked")
        data = response.read(20_000_001)
    if len(data) > 20_000_000:
        raise ValueError("CSV exceeds 20 MB cap; use a storage/feed integration")
    data.decode("utf-8-sig")
    if not data or b"RH_LONG" not in data[:5000] or b"RH_SHORT" not in data[:5000]:
        raise ValueError("Expected authorized TradingView-compatible RH signal CSV; no signals found")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(data)
    print("Downloaded authorized RH CSV to temporary private runner path: " + str(len(data)) + " bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
