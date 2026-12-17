"""Write an editable PowerPoint file (Office Open XML) using only the standard library.

The project does not depend on a PowerPoint package and dependency files are protected, so
this writes the few parts a deck needs: text slides, native tables and speaker notes. Titles
and body text are real placeholders, so they can be edited in PowerPoint, Keynote and LibreOffice.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
from typing import Any
from xml.sax.saxutils import escape
import re
import zipfile

W, H = 12192000, 6858000
_NS = ('xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
       'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"')
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_CT = "application/vnd.openxmlformats-officedocument.presentationml."
_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff\ufffe\uffff]")
_STAMP = (1980, 1, 1, 0, 0, 0)
_TITLE_PH, _BODY_PH, _CONTENT_PH, _EMPTY, _BOLD = 'type="title"', 'type="body" idx="1"', 'idx="1"', "<a:p/>", ' b="1"'


@dataclass
class Slide:
    title: str
    bullets: list[str] = field(default_factory=list)
    table: list[list[str]] | None = None   # first row is the header
    notes: str = ""
    widths: list[float] | None = None      # relative column widths


def _t(value: Any) -> str:
    return escape(" ".join(_BAD.sub("", str(value)).split()))


def _para(text: Any, size: int, *, bold: bool = False, props: str = "") -> str:
    return (f'<a:p>{props}<a:r><a:rPr lang="en-US" sz="{size}"{_BOLD if bold else ""} dirty="0"/>'
            f'<a:t>{_t(text)}</a:t></a:r></a:p>')


def _shape(number: int, name: str, placeholder: str, body: str, xfrm: str = "") -> str:
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{number}" name="{name}"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            f'<p:nvPr><p:ph {placeholder}/></p:nvPr></p:nvSpPr><p:spPr>{xfrm}</p:spPr>'
            f'<p:txBody><a:bodyPr/><a:lstStyle/>{body}</p:txBody></p:sp>')


def _xfrm(x: int, y: int, w: int, h: int, tag: str = "a") -> str:
    return f'<{tag}:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></{tag}:xfrm>'


_TITLE_BOX = _xfrm(609600, 365760, 10972800, 1005840)
_BODY_BOX = _xfrm(609600, 1325880, 10972800, 5029200)
_GROUP = ('<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/>'
          '<a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>')


def _table(rows: list[list[str]], widths: list[float] | None = None) -> str:
    columns = len(rows[0])
    weights = widths if widths and len(widths) == columns else [1.0] * columns
    sizes = [int(10972800 * w / sum(weights)) for w in weights]
    grid = "".join(f'<a:gridCol w="{w}"/>' for w in sizes)
    out = []
    for index, row in enumerate(rows):
        fill = '<a:solidFill><a:srgbClr val="1F3A5F"/></a:solidFill>' if index == 0 else \
            '<a:solidFill><a:srgbClr val="' + ("F3F6FA" if index % 2 else "FFFFFF") + '"/></a:solidFill>'
        color = "FFFFFF" if index == 0 else "1B1F24"
        cells = "".join(
            f'<a:tc><a:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-US" sz="1400"{_BOLD if index == 0 else ""} dirty="0">'
            f'<a:solidFill><a:srgbClr val="{color}"/></a:solidFill></a:rPr><a:t>{_t(cell)}</a:t></a:r></a:p></a:txBody>'
            f'<a:tcPr>{fill}</a:tcPr></a:tc>' for cell in row)
        out.append(f'<a:tr h="500000">{cells}</a:tr>')
    return ('<p:graphicFrame><p:nvGraphicFramePr><p:cNvPr id="4" name="Table"/><p:cNvGraphicFramePr><a:graphicFrameLocks noGrp="1"/>'
            f'</p:cNvGraphicFramePr><p:nvPr/></p:nvGraphicFramePr>{_xfrm(609600, 1417320, 10972800, 500000 * len(rows), "p")}'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table"><a:tbl>'
            f'<a:tblPr firstRow="1"/><a:tblGrid>{grid}</a:tblGrid>{"".join(out)}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>')


def _slide_xml(slide: Slide) -> str:
    shapes = _shape(2, "Title", 'type="title"', _para(slide.title, 3200, bold=True))
    if slide.table:
        shapes += _table(slide.table, slide.widths)
    else:
        body = "".join(_para(b, 2000) for b in slide.bullets) or "<a:p/>"
        shapes += _shape(3, "Content", 'idx="1"', body)
    return (f'{_HEAD}<p:sld {_NS}><p:cSld><p:spTree>{_GROUP}{shapes}</p:spTree></p:cSld>'
            '<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')


def _notes_xml(text: str) -> str:
    paragraphs = "".join(_para(line, 1200) for line in str(text).split("\n")) or "<a:p/>"
    image = ('<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide image"/><p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/>'
             '</p:cNvSpPr><p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>')
    return (f'{_HEAD}<p:notes {_NS}><p:cSld><p:spTree>{_GROUP}{image}{_shape(3, "Notes", _BODY_PH, paragraphs)}'
            '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:notes>')


def _theme(name: str) -> str:
    colors = {"dk1": "1B1F24", "lt1": "FFFFFF", "dk2": "1F3A5F", "lt2": "F3F6FA", "accent1": "2F6690", "accent2": "81A4CD",
              "accent3": "3A7D44", "accent4": "B5651D", "accent5": "7A4E9E", "accent6": "8A8D91", "hlink": "2F6690", "folHlink": "7A4E9E"}
    scheme = "".join(f'<a:{k}><a:srgbClr val="{v}"/></a:{k}>' for k, v in colors.items())
    font = '<a:latin typeface="Calibri"/><a:ea typeface=""/><a:cs typeface=""/>'
    fill = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>'
    line = f'<a:ln w="9525">{fill}</a:ln>'
    effect = "<a:effectStyle><a:effectLst/></a:effectStyle>"
    return (f'{_HEAD}<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="{name}"><a:themeElements>'
            f'<a:clrScheme name="{name}">{scheme}</a:clrScheme><a:fontScheme name="{name}"><a:majorFont>{font}</a:majorFont>'
            f'<a:minorFont>{font}</a:minorFont></a:fontScheme><a:fmtScheme name="{name}"><a:fillStyleLst>{fill * 3}</a:fillStyleLst>'
            f'<a:lnStyleLst>{line * 3}</a:lnStyleLst><a:effectStyleLst>{effect * 3}</a:effectStyleLst>'
            f'<a:bgFillStyleLst>{fill * 3}</a:bgFillStyleLst></a:fmtScheme></a:themeElements></a:theme>')


_MAP = ('<p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" '
        'accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>')
_BG = '<p:bg><p:bgPr><a:solidFill><a:schemeClr val="bg1"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>'


def _master() -> str:
    fill = '<a:solidFill><a:schemeClr val="{}"/></a:solidFill><a:latin typeface="+mn-lt"/>'
    levels = "".join(f'<a:lvl{n}pPr marL="{285750 * n}" indent="-285750"><a:spcBef><a:spcPts val="800"/></a:spcBef><a:buFont typeface="Arial"/>'
                     f'<a:buChar char="&#8226;"/><a:defRPr sz="2000">{fill.format("tx1")}</a:defRPr></a:lvl{n}pPr>' for n in (1, 2))
    return (f'{_HEAD}<p:sldMaster {_NS}><p:cSld>{_BG}<p:spTree>{_GROUP}'
            f'{_shape(2, "Title", _TITLE_PH, _EMPTY, _TITLE_BOX)}{_shape(3, "Content", _BODY_PH, _EMPTY, _BODY_BOX)}'
            f'</p:spTree></p:cSld>{_MAP}<p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst><p:txStyles>'
            f'<p:titleStyle><a:lvl1pPr algn="l"><a:buNone/><a:defRPr sz="3200" b="1">{fill.format("tx2")}</a:defRPr></a:lvl1pPr></p:titleStyle>'
            f'<p:bodyStyle>{levels}</p:bodyStyle><p:otherStyle/></p:txStyles></p:sldMaster>')


def _layout() -> str:
    return (f'{_HEAD}<p:sldLayout {_NS} type="obj" preserve="1"><p:cSld name="Title and Content"><p:spTree>{_GROUP}'
            f'{_shape(2, "Title", _TITLE_PH, _EMPTY, _TITLE_BOX)}{_shape(3, "Content", _CONTENT_PH, _EMPTY, _BODY_BOX)}'
            '</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>')


def _notes_master() -> str:
    image = ('<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide image"/><p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr>'
             f'<p:nvPr><p:ph type="sldImg" idx="2"/></p:nvPr></p:nvSpPr><p:spPr>{_xfrm(685800, 1143000, 5486400, 3086100)}'
             '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:sp>')
    body = _shape(3, "Notes", 'type="body" idx="1"', "<a:p/>", _xfrm(685800, 4400550, 5486400, 3600450))
    return (f'{_HEAD}<p:notesMaster {_NS}><p:cSld>{_BG}<p:spTree>{_GROUP}{image}{body}</p:spTree></p:cSld>{_MAP}'
            '<p:notesStyle><a:lvl1pPr><a:defRPr sz="1200"/></a:lvl1pPr></p:notesStyle></p:notesMaster>')


def _rels(*targets: tuple[str, str]) -> str:
    rows = "".join(f'<Relationship Id="rId{i}" Type="{_REL}/{kind}" Target="{target}"/>' for i, (kind, target) in enumerate(targets, 1))
    return f'{_HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rows}</Relationships>'


def write_pptx(slides: list[Slide], *, title: str) -> bytes:
    """Return the bytes of a valid, editable deck. The same input always gives the same bytes."""
    if not slides:
        raise ValueError("A presentation needs at least one slide.")
    for slide in slides:
        if slide.table and (not slide.table[0] or any(len(r) != len(slide.table[0]) for r in slide.table)):
            raise ValueError("Table rows must all have the same number of cells.")
    n = len(slides)
    parts: dict[str, str] = {}
    overrides = [("/ppt/presentation.xml", _CT + "presentation.main+xml"), ("/ppt/slideMasters/slideMaster1.xml", _CT + "slideMaster+xml"),
                 ("/ppt/slideLayouts/slideLayout1.xml", _CT + "slideLayout+xml"), ("/ppt/notesMasters/notesMaster1.xml", _CT + "notesMaster+xml"),
                 ("/ppt/theme/theme1.xml", "application/vnd.openxmlformats-officedocument.theme+xml"),
                 ("/ppt/theme/theme2.xml", "application/vnd.openxmlformats-officedocument.theme+xml"),
                 ("/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"),
                 ("/docProps/app.xml", "application/vnd.openxmlformats-officedocument.extended-properties+xml")]
    for i in range(1, n + 1):
        overrides += [(f"/ppt/slides/slide{i}.xml", _CT + "slide+xml"), (f"/ppt/notesSlides/notesSlide{i}.xml", _CT + "notesSlide+xml")]
    parts["[Content_Types].xml"] = (
        f'{_HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        + "".join(f'<Override PartName="{p}" ContentType="{c}"/>' for p, c in overrides) + "</Types>")
    parts["_rels/.rels"] = (
        f'{_HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f'<Relationship Id="rId1" Type="{_REL}/officeDocument" Target="ppt/presentation.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
        f'<Relationship Id="rId3" Type="{_REL}/extended-properties" Target="docProps/app.xml"/></Relationships>')
    parts["docProps/core.xml"] = (
        f'{_HEAD}<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        f'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{_t(title)}</dc:title></cp:coreProperties>')
    parts["docProps/app.xml"] = (f'{_HEAD}<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
                                 f'<Application>Research Workspace</Application><Slides>{n}</Slides></Properties>')
    ids = "".join(f'<p:sldId id="{255 + i}" r:id="rId{i + 2}"/>' for i in range(1, n + 1))
    parts["ppt/presentation.xml"] = (
        f'{_HEAD}<p:presentation {_NS}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
        f'<p:notesMasterIdLst><p:notesMasterId r:id="rId2"/></p:notesMasterIdLst><p:sldIdLst>{ids}</p:sldIdLst>'
        f'<p:sldSz cx="{W}" cy="{H}"/><p:notesSz cx="6858000" cy="9144000"/></p:presentation>')
    parts["ppt/_rels/presentation.xml.rels"] = _rels(("slideMaster", "slideMasters/slideMaster1.xml"), ("notesMaster", "notesMasters/notesMaster1.xml"),
                                                     *[("slide", f"slides/slide{i}.xml") for i in range(1, n + 1)], ("theme", "theme/theme1.xml"))
    parts["ppt/slideMasters/slideMaster1.xml"] = _master()
    parts["ppt/slideMasters/_rels/slideMaster1.xml.rels"] = _rels(("slideLayout", "../slideLayouts/slideLayout1.xml"), ("theme", "../theme/theme1.xml"))
    parts["ppt/slideLayouts/slideLayout1.xml"] = _layout()
    parts["ppt/slideLayouts/_rels/slideLayout1.xml.rels"] = _rels(("slideMaster", "../slideMasters/slideMaster1.xml"))
    parts["ppt/notesMasters/notesMaster1.xml"] = _notes_master()
    parts["ppt/notesMasters/_rels/notesMaster1.xml.rels"] = _rels(("theme", "../theme/theme2.xml"))
    parts["ppt/theme/theme1.xml"], parts["ppt/theme/theme2.xml"] = _theme("Research"), _theme("Notes")
    for i, slide in enumerate(slides, 1):
        parts[f"ppt/slides/slide{i}.xml"] = _slide_xml(slide)
        parts[f"ppt/slides/_rels/slide{i}.xml.rels"] = _rels(("slideLayout", "../slideLayouts/slideLayout1.xml"), ("notesSlide", f"../notesSlides/notesSlide{i}.xml"))
        parts[f"ppt/notesSlides/notesSlide{i}.xml"] = _notes_xml(slide.notes)
        parts[f"ppt/notesSlides/_rels/notesSlide{i}.xml.rels"] = _rels(("notesMaster", "../notesMasters/notesMaster1.xml"), ("slide", f"../slides/slide{i}.xml"))
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in parts.items():
            archive.writestr(zipfile.ZipInfo(name, _STAMP), content.encode("utf-8"), zipfile.ZIP_DEFLATED)
    return buffer.getvalue()
