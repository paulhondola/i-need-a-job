import httpx
from httpx_retries import Retry, RetryTransport

# Every request here is a read-only search, so POST is safe to retry too.
RETRY = Retry(
    total=3,
    backoff_factor=0.5,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=["GET", "POST"],
    respect_retry_after_header=True,
    max_backoff_wait=30.0,
)


def build_client(
    transport: httpx.BaseTransport | None = None, retry: Retry = RETRY
) -> httpx.Client:
    """httpx client that retries 429/5xx. When retries run out the last response is returned,
    so callers' raise_for_status() raises HTTPStatusError as before."""
    return httpx.Client(
        transport=RetryTransport(transport=transport, retry=retry),
        timeout=30,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
        },
        follow_redirects=True,
    )


HTTP = build_client()
