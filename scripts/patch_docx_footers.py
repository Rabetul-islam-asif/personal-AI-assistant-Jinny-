#!/usr/bin/env python3
"""Post-process the generated docx for WPS/Office page-number compatibility:
1. Remove empty <w:pgNumType/> emitted for the cover section.
2. Patch footer PAGE fields with explicit format switches:
   - footer referenced by the upperRoman section -> PAGE \\* ROMAN \\* MERGEFORMAT
   - footer referenced by the decimal section    -> PAGE \\* arabic \\* MERGEFORMAT
"""
import re
import shutil
import sys
import zipfile

path = sys.argv[1]
tmp = path + ".tmp"

with zipfile.ZipFile(path, "r") as zin:
    names = zin.namelist()
    data = {n: zin.read(n) for n in names}

doc = data["word/document.xml"].decode("utf-8")

# 1. remove empty pgNumType (cover section)
doc = doc.replace("<w:pgNumType/>", "")

# 1b. dedupe TOC: this docx-js version embeds a native first-entry hyperlink
#     (PAGEREF without cached result) inside the TOC field's separate paragraph;
#     the placeholder script inserts its own entries after it. Remove the native one.
m = re.search(
    r'(<w:instrText[^>]*>\s*TOC\s[^<]*</w:instrText>\s*</w:r>\s*'
    r'<w:r>\s*<w:fldChar w:fldCharType="separate"/>\s*</w:r>)'
    r'(<w:hyperlink[\s\S]*?</w:hyperlink>)',
    doc,
)
if m:
    doc = doc[: m.start(2)] + doc[m.end(2):]
    print("removed native duplicate first TOC entry")
else:
    print("no native duplicate TOC entry found (ok)")

# 1c. compress placeholder TOC entry spacing so the TOC page holds title +
#     entries + refresh note without spilling an orphan line to the next page
doc = doc.replace(
    '<w:spacing w:before="120" w:after="60"/>',
    '<w:spacing w:before="40" w:after="20"/>',
)

# 2. map sections -> footer rIds by pgNumType fmt
sect_blocks = re.findall(r"<w:sectPr[^>]*>.*?</w:sectPr>", doc, flags=re.S)
rid_fmt = {}
for blk in sect_blocks:
    m_fmt = re.search(r'<w:pgNumType[^>]*w:fmt="([^"]+)"', blk)
    fmt = m_fmt.group(1) if m_fmt else None
    for rid in re.findall(r'<w:footerReference[^>]*r:id="([^"]+)"', blk):
        if fmt:
            rid_fmt[rid] = fmt

rels = data["word/_rels/document.xml.rels"].decode("utf-8")
rid_target = dict(re.findall(r'<Relationship[^>]*Id="([^"]+)"[^>]*Target="([^"]+)"', rels))

def patch_footer(xml, switch):
    return re.sub(
        r"(<w:instrText[^>]*>)([^<]*PAGE[^<]*)(</w:instrText>)",
        lambda m: m.group(1) + " PAGE \\* " + switch + " \\* MERGEFORMAT " + m.group(3),
        xml,
    )

patched = []
for rid, fmt in rid_fmt.items():
    target = rid_target.get(rid, "")
    fname = "word/" + target.lstrip("/")
    if fname not in data:
        continue
    switch = "ROMAN" if "oman" in fmt or "ROMAN" in fmt.upper() else "arabic"
    data[fname] = patch_footer(data[fname].decode("utf-8"), switch).encode("utf-8")
    patched.append((fname, switch))

data["word/document.xml"] = doc.encode("utf-8")

with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
    for n in names:
        zout.writestr(n, data[n])
shutil.move(tmp, path)
print("patched footers:", patched)
print("empty pgNumType removed, ok")
