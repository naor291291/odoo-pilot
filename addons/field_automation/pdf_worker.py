"""Local PDF-to-text worker. No network or service credentials are passed in.

Linux resource limits keep malformed/compressed PDFs out of the Odoo process.
"""
import io
import resource
import sys
resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))
resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
from pdfminer.high_level import extract_text
raw = sys.stdin.buffer.read(8 * 1024 * 1024 + 1)
if len(raw) > 8 * 1024 * 1024:
    raise SystemExit(2)
text = extract_text(io.BytesIO(raw), maxpages=20)
sys.stdout.buffer.write(text[:40000].encode('utf-8'))
