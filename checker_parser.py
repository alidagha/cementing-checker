"""C01 structural claims only. No engineering validation, rendering or correction."""
import argparse
import base64
import binascii
from collections import Counter
from io import BytesIO
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import zipfile

from docx import Document
from docx.oxml.ns import qn
from lxml.etree import XMLParser, XMLSyntaxError, _Element, fromstring

ROOT = Path(__file__).resolve().parent
FLUIDS = ("Diesel", "Pre Flush", "Spacer", "Spacer Ahead", "Scavenger", "Main",
          "Lead", "Lead #1", "Lead #2", "Tail", "Spacer Behind", "Displacement Fluid")
SECTIONS = {
    "executive summary": "summary", "well data summary": "hardware",
    "geothermal temperature profile": "geothermal", "fluids sequence": "fluids",
    "cementing program": "cement", "pre-flush program": "preflush",
    "laboratory report": "lab", "cementing procedure": "procedure",
    "operational procedure": "procedure",
    "document control": "excluded", "directional well survey data": "excluded",
    "centralizer placement recommendation": "excluded", "attachments": "excluded",
    "contents": "excluded", "pore/frac pressure": "excluded", "iod": "excluded",
}
LEGACY_HEADINGS = {
    "ii. well data summery": "hardware",
    "v. cement program": "cement",
    "vi. spacer program": "preflush",
    "vi. pre flush program": "preflush",
    "vi. pre flush & spacer program": "preflush",
    "vi. pre flash & spacer program": "preflush",
    "vi. pre flush and spacer program": "preflush",
    "viii. vertical well survey data": "excluded",
    "x. attachment": "excluded",
}
NUMERIC_LABEL = re.compile(r"^(volume|weight|slurry weight|density|yield|solution|bhst|bhct|bhsp|mix fluid|base fluid|solution density)(?:\s*\([^)]*\))?$", re.I)
SCALAR = re.compile(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*([A-Za-z°][A-Za-z0-9°/^ .()-]*)?")


class ExtractionError(ValueError):
    """Input is outside the supported, lossless structural subset."""


def norm(text):
    return " ".join(text.split()).casefold()


def heading(text):
    label = norm(text)
    return LEGACY_HEADINGS.get(label) or SECTIONS.get(re.sub(r"^[IVX]+\.\s*", "", label, flags=re.I))


def text_of(element):
    # itertext duplicates python-docx run text; read the actual Word text nodes.
    return "".join(n.text or "" if n.tag == qn("w:t") else
                   "\t" if n.tag == qn("w:tab") else "\n"
                   for n in element.iter()
                   if n.tag in (qn("w:t"), qn("w:tab"), qn("w:br"), qn("w:cr")))


def identity(text, fluid_row=False):
    """Only full printed fluid/result/table anchors establish an identity."""
    text = text.strip()
    legacy = re.fullmatch(r"Lead(?:#| # )([12])((?: Cement Slurry (?:Data|Blend Data|Additives Data|Results)| Slurry)?)", text, re.I)
    if legacy and (fluid_row or legacy[2].casefold() != " slurry"):
        text = f"Lead #{legacy[1]}{legacy[2]}"
    if fluid_row:
        match = re.fullmatch(r"(Main|Lead|Lead #[12]|Tail) Slurry", text, re.I)
        if match:
            text = match[1]
    found = []
    for fluid in FLUIDS:
        if re.fullmatch(re.escape(fluid) + r"(?: Cement Slurry (?:Data|Blend Data|Additives Data|Results)| Results| Additives Data| Lab Results| Rheology)?", text.strip(), re.I):
            found.append(fluid)
    return found


def state_of(raw, numeric=False):
    stripped = raw.strip()
    if not stripped:
        return "MISSING", None, None
    if stripped in ("-", "–", "—"):
        return "DASH", None, None
    if norm(stripped) in ("n/a", "not applicable", "not applicable."):
        return "NA_PRINTED", None, None
    match = SCALAR.fullmatch(stripped)
    if match:
        # Decimal spelling retained; downstream modules decide numeric semantics.
        number, unit = match.groups()
        return ("ZERO" if float(number) == 0 else "NUMBER"), number, unit
    return ("MALFORMED" if numeric else "TEXT"), None, None


def safe_input(path):
    supplied = Path(path)
    if supplied.suffix.lower() != ".docx":
        raise ExtractionError("DOCX input required")
    resolved = supplied.resolve(strict=True)
    if not resolved.is_relative_to(ROOT) or not resolved.is_file():
        raise ExtractionError("Input escapes Checker scratch")
    # Never extract ZIP members to disk. Bound the package before handing it to docx.
    if resolved.stat().st_size > 32 * 1024 * 1024:
        raise ExtractionError("DOCX exceeds 32 MiB input limit")
    data = resolved.read_bytes()
    with zipfile.ZipFile(BytesIO(data)) as package:
        infos = package.infolist()
        if len(infos) > 2048 or sum(i.file_size for i in infos) > 64 * 1024 * 1024:
            raise ExtractionError("DOCX expansion limit")
        names = [i.filename for i in infos]
        if len(set(names)) != len(names):
            raise ExtractionError("Duplicate ZIP parts")
        for item in infos:
            name = PurePosixPath(item.filename)
            if name.is_absolute() or ".." in name.parts or "\\" in item.filename or stat.S_ISLNK(item.external_attr >> 16):
                raise ExtractionError("Unsafe ZIP member")
            if item.flag_bits & 1 or "vbaProject" in item.filename or "/embeddings/" in item.filename:
                raise ExtractionError("Encrypted/active embedded content unsupported")
            if item.filename.endswith((".xml", ".rels")):
                xml = package.read(item)
                if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
                    raise ExtractionError("DTD/entity declarations unsupported")
                if item.filename.endswith(".rels") and re.search(br'TargetMode\s*=\s*[\x22\x27]External', xml, re.I):
                    raise ExtractionError("External relationships unsupported")
        if "word/document.xml" not in names:
            raise ExtractionError("Missing Word main document")
    return data


def inert_body_bookmark_ends(body):
    """Recognize only unique closing markers paired with a preceding paragraph start."""
    end_tag, start_tag, id_attr = qn("w:bookmarkEnd"), qn("w:bookmarkStart"), qn("w:id")
    if body.find(end_tag) is None:
        return set()
    starts, ends = {}, {}
    for position, node in enumerate(body.iter()):
        if node.tag in (start_tag, end_tag):
            group = starts if node.tag == start_tag else ends
            group.setdefault(node.get(id_attr), []).append((position, node))
    safe = set()
    for end in body.findall(end_tag):
        key = end.get(id_attr)
        if (key is None or not re.fullmatch(r"(?:0|[1-9][0-9]*)", key)
                or set(end.attrib) != {id_attr} or len(end)
                or (end.text or "").strip() or (end.tail or "").strip()):
            continue
        if len(starts.get(key, ())) != 1 or len(ends[key]) != 1:
            continue
        start_position, start = starts[key][0]
        if (start_position < ends[key][0][0] and start.getparent().tag == qn("w:p")
                and start.getparent().getparent() is body
                and set(start.attrib) == {id_attr, qn("w:name")}
                and start.get(qn("w:name")) and not len(start)
                and not (start.text or "").strip()):
            safe.add(end)
    return safe


def native_shape_metadata(encoded, geometry_tags):
    """Check Word's optional VML graphics metadata without extracting or rendering it."""
    content_types = "{http://schemas.openxmlformats.org/package/2006/content-types}"
    relationships = "{http://schemas.openxmlformats.org/package/2006/relationships}"
    relation_type = "http://schemas.microsoft.com/office/2006/relationships/"
    parts = {
        "[Content_Types].xml": {content_types + t for t in ("Types", "Default", "Override")},
        "_rels/.rels": {relationships + t for t in ("Relationships", "Relationship")},
        "drs/e2oDoc.xml": geometry_tags,
        "drs/downrev.xml": {qn("a:bounds"), qn("a:downRevStg")},
    }
    if len(encoded) > 16384:
        return False
    try:
        raw = base64.b64decode(re.sub(r"[ \r\n\t]", "", encoded), validate=True)
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            members = archive.infolist()
            if (len(members) != len(parts) or {m.filename for m in members} != set(parts)
                    or sum(m.file_size for m in members) > 16384
                    or any(m.flag_bits & 1 or stat.S_ISLNK(m.external_attr >> 16) for m in members)):
                return False
            for member in members:
                xml = archive.read(member)
                root = fromstring(xml, XMLParser(resolve_entities=False, no_network=True, load_dtd=False))
                if root.getroottree().docinfo.doctype:
                    return False
                for element in root.iter():
                    if (element.tag not in parts[member.filename] or (element.text or "").strip()
                            or (element.tail or "").strip()
                            or any(_active_shape_attribute(attr) for attr in element.attrib)):
                        return False
                if member.filename == "_rels/.rels":
                    expected = {
                        ("drs/e2oDoc.xml", relation_type + "graphicFrameDoc"),
                        ("drs/downrev.xml", relation_type + "downRev"),
                    }
                    if (len(root) != 2 or any(set(child.attrib) != {"Id", "Target", "Type"} for child in root)
                            or {(child.get("Target"), child.get("Type")) for child in root} != expected):
                        return False
    except (binascii.Error, ValueError, OSError, RuntimeError, NotImplementedError, XMLSyntaxError, zipfile.BadZipFile):
        return False
    return True


def _active_shape_attribute(attr):
    name = attr.rsplit("}", 1)[-1].casefold()
    return (attr.startswith(qn("r:id").rsplit("}", 1)[0] + "}") or name.startswith("on")
            or name in {"href", "src", "targetmode"})


def document_control_date_box(node, block):
    """Prove the two equivalent native drawing alternatives and literal date payload."""
    mc = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
    wps = "{http://schemas.microsoft.com/office/word/2010/wordprocessingShape}"
    wp14 = "{http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing}"
    vml = "{urn:schemas-microsoft-com:vml}"
    paths = (
        (wps + "txbx", wps + "wsp", qn("a:graphicData"), qn("a:graphic"),
         qn("wp:anchor"), qn("w:drawing"), mc + "Choice"),
        (vml + "textbox", vml + "shape", qn("w:pict"), mc + "Fallback"),
    )
    ancestors = list(node.iterancestors())
    path = next((p for p in paths if tuple(a.tag for a in ancestors[:len(p)]) == p), None)
    if path is None or len(ancestors) < len(path) + 3:
        return False
    alternate, run, paragraph, *outer = ancestors[len(path):]
    if (alternate.tag != (mc + "AlternateContent") or run.tag != qn("w:r")
            or paragraph.tag != qn("w:p")):
        return False
    if paragraph is not block and not (
            len(outer) >= 3 and outer[2] is block
            and tuple(a.tag for a in outer[:3]) == (qn("w:tc"), qn("w:tr"), qn("w:tbl"))):
        return False
    if [a.tag for a in alternate] != [(mc + "Choice"), (mc + "Fallback")]:
        return False
    twin_boxes = [list(a.iter(qn("w:txbxContent"))) for a in alternate]
    if any(len(boxes) != 1 for boxes in twin_boxes):
        return False
    # Only the observed native shape and its inert geometry/formatting are allowed.
    allowed = {mc + name for name in ("AlternateContent", "Choice", "Fallback")}
    allowed.update(wps + name for name in ("wsp", "txbx", "spPr", "cNvSpPr", "bodyPr"))
    allowed.update(wp14 + name for name in ("sizeRelH", "sizeRelV", "pctHeight", "pctWidth"))
    allowed.update(vml + name for name in ("shape", "textbox"))
    allowed.update(qn("w:" + name) for name in ("drawing", "pict"))
    allowed.update(qn("a:" + name) for name in (
        "graphic", "graphicData", "avLst", "ext", "ln", "noAutofit", "noFill", "off",
        "prstGeom", "prstTxWarp", "xfrm",
    ))
    allowed.update(qn("wp:" + name) for name in (
        "anchor", "cNvGraphicFramePr", "docPr", "effectExtent", "extent", "posOffset",
        "positionH", "positionV", "simplePos", "wrapNone",
    ))
    pending = [alternate]
    while pending:
        part = pending.pop()
        if part.tag == qn("w:txbxContent"):
            continue
        if part.tag not in allowed or any(_active_shape_attribute(attr) for attr in part.attrib):
            return False
        opaque_attr = "{urn:schemas-microsoft-com:office:office}gfxdata"
        if opaque_attr in part.attrib:
            geometry = {
                wps + name for name in ("wsp", "txbx", "spPr", "cNvPr", "cNvSpPr", "bodyPr")
            }
            geometry.update(qn("a:" + name) for name in (
                "graphic", "graphicData", "avLst", "ext", "ln", "noAutofit",
                "noFill", "off", "prstGeom", "prstTxWarp", "xfrm",
            ))
            geometry.update(qn("wp:" + name) for name in ("e2oholder", "effectOffset"))
            if part.tag != vml + "shape" or not native_shape_metadata(part.get(opaque_attr), geometry):
                return False
        pending.extend(part)
    text = text_of(node)
    if not re.fullmatch(r" ?[0-9]{4}/[0-9]{2}/[0-9]{2}", text):
        return False
    child_tags = {
        "txbxContent": {"p"}, "p": {"pPr", "r"}, "r": {"rPr", "t"},
        "pPr": {"pStyle", "jc", "rPr"}, "rPr": {"rFonts", "color", "sz", "szCs", "lang"},
    }
    for box in (boxes[0] for boxes in twin_boxes):
        if text_of(box) != text:
            return False
        for n in box.iter():
            if not isinstance(n.tag, str) or not n.tag.startswith(qn("w:p")[:-1]):
                return False
            tag = n.tag.rsplit("}", 1)[-1]
            if any(child.tag not in {qn("w:" + name) for name in child_tags.get(tag, ())}
                   for child in n):
                return False
            # CT_P/CT_R.text are projections of descendants, not raw XML character data.
            if (tag != "t" and (_Element.text.__get__(n) or "").strip()) or (n.tail or "").strip():
                return False
    return True


def parse_docx(path):
    """Return deterministic JSON-compatible records; never write or access network."""
    digest = None
    try:
        data = safe_input(path)
        digest = hashlib.sha256(data).hexdigest()
        document = Document(BytesIO(data))
        body = document.element.body
        unsupported = ("altChunk", "ins", "del", "sym", "object")
        for tag in unsupported:
            if next(body.iter(qn("w:" + tag)), None) is not None:
                raise ExtractionError("Unsupported body structure: " + tag)
        safe_ends = inert_body_bookmark_ends(body)
        if any(block not in safe_ends and block.tag not in (qn("w:p"), qn("w:tbl"), qn("w:sdt"), qn("w:sectPr")) for block in body):
            raise ExtractionError("Unsupported top-level Word structure")
        records = []
        excluded_wrappers = []
        section, nearest, group = "excluded", None, []
        stage = None
        counters = Counter()
        table_number = 0

        def exclude_wrapper(node, bi, reason):
            excluded_wrappers.append({"body_block": bi, "xml_path": body.getroottree().getpath(node),
                                      "reason": reason})

        def excluded_toc(node):
            gallery = node.find("./" + qn("w:sdtPr") + "/" + qn("w:docPartObj") + "/" + qn("w:docPartGallery"))
            content = node.find(qn("w:sdtContent"))
            if gallery is None or gallery.get(qn("w:val")) != "Table of Contents" or content is None:
                return False
            if any(c.tag != qn("w:p") for c in content) or len(list(node.iter(qn("w:sdt")))) != 1 or next(node.iter(qn("w:txbxContent")), None) is not None:
                return False
            if not any(re.match(r"\s*TOC\s+", n.text or "") for n in node.iter(qn("w:instrText"))):
                return False
            for p in content:
                style = p.find("./" + qn("w:pPr") + "/" + qn("w:pStyle"))
                name = style.get(qn("w:val"), "") if style is not None else ""
                if text_of(p).strip() and not (re.fullmatch(r"TOC\d+", name) or (name == "TOCHeading" and norm(text_of(p)) == "contents")):
                    return False
            return True

        def check_wrappers(block, bi):
            for node in block.iter():
                if node.tag == qn("w:sdt"):
                    raise ExtractionError("Unsupported in-scope/unproven content control")
                if node.tag != qn("w:txbxContent"):
                    continue
                cover = (section == "excluded" and nearest is None and block.tag == qn("w:tbl")
                         and norm(text_of(node)) == "cementing program"
                         and "client:" in norm(text_of(block)) and "type of job:" in norm(text_of(block)))
                control = (section == "excluded" and nearest is not None
                           and re.sub(r"^[ivx]+\.\s*", "", norm(nearest)) == "document control"
                           and not text_of(node).strip())
                control_date = (section == "excluded" and nearest is not None
                                and norm(nearest) == "i. document control"
                                and document_control_date_box(node, block))
                if not (cover or control or control_date):
                    raise ExtractionError("Unsupported in-scope/unproven textbox")
                exclude_wrapper(node, bi, "cover title" if cover else
                                "dated Document Control textbox" if control_date else "empty Document Control textbox")

        def emit(raw, locator, label=None, column=None, association=None, anchor=None):
            if section == "excluded":
                return
            # Explicit excluded row/paragraph anchors; no numerical content is assessed.
            low = norm(raw)
            note_body = re.sub(r"^note\s+\d+\s*:\s*", "", low)
            if note_body == "the pore and frac pressure is based on mud weight density.":
                return
            if re.match(r"^(contents\b|iod\b|pore[/ /-]*frac\b|centralizer\b|well schematic:|temperature profile chart:|pressure and fluid sequence charts:|pumping simulation charts:)", low):
                return
            value_state, scalar, unit = state_of(raw, bool(label and raw != label and NUMERIC_LABEL.fullmatch(label.strip())))
            assoc = group if association is None else association
            counters[section] += 1
            step = re.match(r"\s*(\d+)[.)]\s", raw) if section == "procedure" else None
            note = re.match(r"\s*NOTE\s+(\d+)\s*:", raw, re.I)
            records.append({"source_order": len(records), "section": section,
                "ordinal_inside_section": counters[section], "heading": nearest,
                "locator": locator, "table_anchor": anchor,
                "printed_label": label, "column_label": column, "raw_text": raw,
                "value_state": value_state, "parsed_scalar": scalar, "unit": unit,
                "association": assoc[0] if len(assoc) == 1 else None,
                "association_state": "EXPLICIT" if len(assoc) == 1 else "AMBIGUOUS" if len(assoc) > 1 else "NOT_VERIFIABLE",
                "association_candidates": assoc, "step": int(step[1]) if step else None,
                "stage": stage,
                "note": int(note[1]) if note else None,
                "verification_status": "NOT_VERIFIABLE", "source_document_sha256": digest})

        def walk_table(table, block, path, inherited):
            nonlocal table_number
            table_number += 1
            tn = table_number
            rows = table.findall(qn("w:tr"))
            first = [text_of(c) for c in rows[0].findall(qn("w:tc"))] if rows else []
            anchor = " | ".join(dict.fromkeys(t for t in first if t.strip()))
            explicit = list(dict.fromkeys(f for t in first for f in identity(t)))
            assoc = explicit or inherited
            # A table anchor cannot silently override a contradictory printed lab heading.
            if explicit and inherited and explicit != inherited and section == "lab":
                assoc = list(dict.fromkeys(inherited + explicit))
            headers = []
            for ri, row in enumerate(rows):
                cells = row.findall(qn("w:tc"))
                cell_texts = [text_of(c) for c in cells]
                if cell_texts and norm(cell_texts[0]).startswith(("iod", "pore/frac", "centralizer placement")):
                    continue
                if cell_texts and norm(cell_texts[0]) in ("item", "material type", "rpm", "type", "md (m)", "description"):
                    headers = cell_texts
                row_assoc = identity(cell_texts[0], fluid_row=True) if section == "fluids" and cell_texts else []
                col = 0
                for ci, cell in enumerate(cells):
                    span = cell.find("./" + qn("w:tcPr") + "/" + qn("w:gridSpan"))
                    width = int(span.get(qn("w:val"))) if span is not None else 1
                    left = cell_texts[ci - 1] if ci else ""
                    label = left if NUMERIC_LABEL.fullmatch(left.strip()) else (cell_texts[0] if cell_texts else None)
                    column_label = headers[ci] if ci < len(headers) else None
                    if column_label and norm(column_label).startswith("iod"):
                        col += width
                        continue
                    for pi, child in enumerate(cell):
                        loc = {"body_block": block, "table": tn, "table_path": path, "row": ri, "column": col, "column_span": width, "paragraph": pi}
                        if child.tag == qn("w:p"):
                            emit(text_of(child), loc, label, column_label, row_assoc or assoc, anchor)
                        elif child.tag == qn("w:tbl"):
                            walk_table(child, block, path + [ri, col], assoc)
                    col += width

        for bi, block in enumerate(body):
            if block.tag == qn("w:sdt"):
                if not excluded_toc(block):
                    raise ExtractionError("Unsupported in-scope/unproven content control")
                exclude_wrapper(block, bi, "TOC gallery, field and paragraph styles")
                continue
            if block.tag == qn("w:p"):
                raw = text_of(block)
                new_section = heading(raw)
                if new_section is not None:
                    section, nearest, group = new_section, raw, []
                    stage = None
                elif raw.strip() and not identity(raw) and (style := block.find("./" + qn("w:pPr") + "/" + qn("w:pStyle"))) is not None and style.get(qn("w:val"), "").lower().startswith("heading"):
                    # Unknown headings break inherited identity, never invent applicability.
                    group = []
                    nearest = raw
                    section = "unknown"
                    stage = None
                explicit = identity(raw)
                if explicit:
                    group = explicit
                    stage = None
                stage_match = re.fullmatch(r"\s*Stage\s+(\d+)\s*:?\s*", raw, re.I)
                if stage_match:
                    stage = int(stage_match[1])
                check_wrappers(block, bi)
                emit(raw, {"body_block": bi, "paragraph": bi, "table": None}, anchor=None)
            elif block.tag == qn("w:tbl"):
                check_wrappers(block, bi)
                if section != "excluded":
                    walk_table(block, bi, [], group)
        return {"schema_version": "c01.1", "status": "EXTRACTED_UNVERIFIED",
                "source_document_sha256": digest, "records": records, "excluded_wrappers": excluded_wrappers,
                "summary": {"records": len(records), "sections": dict(counters),
                            "value_states": dict(Counter(r["value_state"] for r in records))}}
    except (ExtractionError, OSError, ValueError, KeyError, XMLSyntaxError, zipfile.BadZipFile) as error:
        return {"schema_version": "c01.1", "status": "REJECTED", "source_document_sha256": digest,
                "records": [], "error": str(error)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("docx")
    args = parser.parse_args()
    result = parse_docx(args.docx)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
    return 2 if result["status"] == "REJECTED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
