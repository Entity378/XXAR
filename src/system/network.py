import urllib.error
import urllib.request

from src.system.logger import get_logger

logger = get_logger(__name__)


def open_url(request, timeout):
    # Every request verifies the server's certificate, the downloads of the installers and tools XXAR runs too.
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.URLError as error:
        if "CERTIFICATE_VERIFY_FAILED" in str(error):
            logger.error(f"[Network] The certificate of {getattr(request, 'full_url', request)} could not be verified")
        raise
