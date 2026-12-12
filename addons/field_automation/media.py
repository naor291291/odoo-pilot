"""Conservative original-file validation; no macros, external OCR or executable files."""
import base64
import io
import zipfile
from pathlib import PurePosixPath

from PIL import Image
from lxml import etree
from odoo.tools.pdf import PdfReaderBase
from .extraction import decode_pdf, pdf_text, MAX_PDF, MAX_TEXT

TYPES = {'.pdf': 'application/pdf', '.png': 'image/png', '.jpg': 'image/jpeg',
         '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.txt': 'text/plain',
         '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'}


def decode_file(part, extract_text=False):
    name, data = part['name'], part['data']
    suffix = PurePosixPath(name.lower()).suffix
    if suffix not in TYPES or len(data) > 4 * ((MAX_PDF + 2) // 3):
        raise ValueError('סוג קובץ או גודל אינו נתמך.')
    raw = base64.b64decode(data, validate=True)
    if not raw or len(raw) > MAX_PDF:
        raise ValueError('קובץ ריק או גדול מדי.')
    text = ''
    if suffix == '.pdf':
        raw, _ = decode_pdf(data, PdfReaderBase)
        text = pdf_text(raw) if extract_text else ''
    elif suffix in ('.png', '.jpg', '.jpeg', '.webp'):
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in {'PNG', 'JPEG', 'WEBP'} or image.width * image.height > 16_000_000:
                raise ValueError('תמונה גדולה מדי או לא תקינה.')
            actual = Image.MIME[image.format]
            if actual != TYPES[suffix]:
                raise ValueError('סוג התמונה אינו תואם לשם.')
            image.verify()
    elif suffix == '.txt':
        text = raw.decode('utf-8')
        if '\x00' in text or len(text) > MAX_TEXT:
            raise ValueError('קובץ טקסט אינו נתמך.')
    else:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            infos = archive.infolist()
            if len({i.filename for i in infos}) != len(infos) or len(infos) > 100 or sum(i.file_size for i in infos) > MAX_PDF:
                raise ValueError('מסמך דחוס גדול מדי.')
            if any(i.flag_bits & 1 or '..' in PurePosixPath(i.filename).parts or i.filename.startswith('/')
                   or 'vbaproject' in i.filename.lower() or '/embeddings/' in i.filename.lower() or '/activex/' in i.filename.lower() for i in infos):
                raise ValueError('מסמך פעיל או מוגן אינו נתמך.')
            for info in infos:
                if info.filename.endswith('.rels'):
                    rels = etree.fromstring(archive.read(info), etree.XMLParser(resolve_entities=False, no_network=True))
                    if any(el.get('TargetMode') == 'External' for el in rels):
                        raise ValueError('מסמך עם קישורים חיצוניים אינו נתמך.')
            root = etree.fromstring(archive.read('word/document.xml'), etree.XMLParser(resolve_entities=False, no_network=True))
            if root.getroottree().docinfo.doctype:
                raise ValueError('מסמך עם DTD אינו נתמך.')
            text = '\n'.join(root.itertext())[:MAX_TEXT]
    return raw, TYPES[suffix], text[:MAX_TEXT]
