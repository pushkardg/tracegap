"""Post-process the pandoc .docx: black headings, readable tables, ACM-style 'et al.'."""
import re
import sys
import zipfile

src, dst = sys.argv[1], sys.argv[2]
z = zipfile.ZipFile(src)
files = {n: z.read(n) for n in z.namelist()}

st = files["word/styles.xml"].decode()
st = re.sub(r'<w:color [^>]*/>', '<w:color w:val="000000"/>', st)
st = re.sub(r'(<w:rFonts )[^>]*/>', r'\1w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="Times New Roman" w:cs="Times New Roman"/>', st)
files["word/styles.xml"] = st.encode()

doc = files["word/document.xml"].decode()
TEXT_W = 9360  # 6.5 in in twentieths of a point
WIDTHS = {10: [2100, 1420] + [730] * 8, 7: [2900] + [1076] * 6}


def fix_table(m):
    t = m.group(0)
    ncols = len(re.findall(r"<w:gridCol\b", t))
    widths = WIDTHS.get(ncols)
    if widths:
        widths[-1] += TEXT_W - sum(widths)
        grid = "<w:tblGrid>" + "".join(f'<w:gridCol w:w="{w}"/>' for w in widths) + "</w:tblGrid>"
        t = re.sub(r"<w:tblGrid>.*?</w:tblGrid>", grid, t, flags=re.S)
        t = re.sub(r'<w:tblW [^>]*/>', f'<w:tblW w:w="{TEXT_W}" w:type="dxa"/>', t)
        t = t.replace("<w:tblPr>", '<w:tblPr><w:tblLayout w:type="fixed"/>', 1)

        def cell(mm, i=[0]):
            return mm.group(0)
        rows = re.findall(r"<w:tr\b.*?</w:tr>", t, flags=re.S)
        for row in rows:
            new_row, k = row, 0
            cells = re.findall(r"<w:tc>.*?</w:tc>", row, flags=re.S)
            for c in cells:
                w = widths[min(k, len(widths) - 1)]
                if "<w:tcPr>" in c:
                    nc = re.sub(r"<w:tcW [^>]*/>", "", c).replace("<w:tcPr>", f'<w:tcPr><w:tcW w:w="{w}" w:type="dxa"/>', 1)
                else:
                    nc = c.replace("<w:tc>", f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/></w:tcPr>', 1)
                new_row = new_row.replace(c, nc, 1)
                k += 1
            t = t.replace(row, new_row, 1)
    # 8.5 pt text in tables, compact spacing
    t = re.sub(r"<w:r>(?!<w:rPr>)", '<w:r><w:rPr><w:sz w:val="17"/><w:szCs w:val="17"/></w:rPr>', t)
    t = re.sub(r"<w:rPr>((?:(?!</w:rPr>).)*)</w:rPr>",
               lambda mm: mm.group(0) if "<w:sz " in mm.group(1) else
               "<w:rPr>" + mm.group(1) + '<w:sz w:val="17"/><w:szCs w:val="17"/></w:rPr>', t, flags=re.S)
    t = re.sub(r"<w:pPr>", '<w:pPr><w:spacing w:before="0" w:after="0"/>', t)
    t = re.sub(r"<w:p>(?!<w:pPr>)", '<w:p><w:pPr><w:spacing w:before="0" w:after="0"/></w:pPr>', t)
    return t


doc = re.sub(r"<w:tbl>.*?</w:tbl>", fix_table, doc, flags=re.S)
doc = doc.replace(", and others", " et al.").replace(" and others", " et al.").replace("et al..", "et al.")
# keep each table on one page: every row's paragraphs keep with the next row
def keep(m):
    t = m.group(0)
    t = t.replace('<w:spacing w:before="0" w:after="0"/>', '<w:keepNext/><w:spacing w:before="0" w:after="0"/>')
    return t
doc = re.sub(r"<w:tbl>.*?</w:tbl>", keep, doc, flags=re.S)
def cap_keep(m):
    para = m.group(0)
    if re.search(r">Table \d\.<", para):
        if "<w:pPr>" in para:
            para = para.replace("<w:pPr>", "<w:pPr><w:keepNext/>", 1)
        else:
            para = re.sub(r"^<w:p>", "<w:p><w:pPr><w:keepNext/></w:pPr>", para)
    return para
doc = re.sub(r"<w:p>(?:(?!</w:p>).)*?</w:p>", cap_keep, doc, flags=re.S)
files["word/document.xml"] = doc.encode()
out = zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED)
for n, b in files.items():
    if not n.endswith("/"):
        out.writestr(n, b)
out.close()
