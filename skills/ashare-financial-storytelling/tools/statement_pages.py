"""Read painted statement glyphs when tagged replacement text corrupts the header."""
import re


def _units(text):
    return set(re.findall(r'(?:单位[：:]?(?:人民币)?|人民币)(百万元|万元|千元|元)', text))


class PrintedPage:
    def __init__(self, page, pdf):
        self.page = page
        self.pdf = pdf

    def __getattr__(self, key):
        return getattr(self.page, key)

    def get_text(self, option='text', **kwargs):
        if option not in ('text', 'words'):
            return self.page.get_text(option, **kwargs)
        flags = self.pdf.TEXTFLAGS_WORDS if option == 'words' else self.pdf.TEXTFLAGS_TEXT
        return self.page.get_text(option, flags=flags | self.pdf.TEXT_IGNORE_ACTUALTEXT, **kwargs)

    def get_textbox(self, rect):
        return self.get_text(clip=self.pdf.Rect(rect))


def printed_page(page):
    if isinstance(page, PrintedPage) or not hasattr(page, 'get_texttrace'):
        return page
    import pymupdf as pdf
    if not hasattr(pdf, 'TEXT_IGNORE_ACTUALTEXT'):
        return page
    # Cache the decision, not Page objects (which keep the PDF alive).
    doc = page.parent
    if not hasattr(doc, '_statement_layers'):
        doc._statement_layers = {}
    cache = doc._statement_layers
    if page.number not in cache:
        physical = PrintedPage(page, pdf)
        text = re.sub(r'\s+', '', physical.get_text())
        title = re.search(r'合并(?:资产负债表|利润表|现金流量表)', text[:140])
        use = False
        if title:
            raw = re.sub(r'\s+', '', page.get_text())
            header = text[title.end():].split('未经审计')[0][:135]
            if raw != text and _units(header) and re.search(r'20\d\d年',header):
                declared = _units(raw[:150])
                if len(_units(header)) != 1 or (declared and declared != _units(header)):
                    raise ValueError('CONFLICTING_STATEMENT_HEADER_UNITS')
                # Require visible glyph evidence, never an invisible alternate OCR layer.
                visible = ''.join(chr(ch[0]) for span in page.get_texttrace()
                                  if span['type'] in (0,1) and span['opacity']>0
                                  for ch in span['chars'] if ch[0]>=0)
                visible = re.sub(r'\s+', '', visible)
                if title[0] not in visible or not _units(header)<=_units(visible):
                    raise ValueError('STATEMENT_VISIBLE_HEADER_UNPROVEN')
                use = True
        cache[page.number] = use
    return PrintedPage(page, pdf) if cache[page.number] else page
