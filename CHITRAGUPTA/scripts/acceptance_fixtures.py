"""Build fictional documents from the exact text in acceptance labels."""
import csv
import io

from openpyxl import Workbook
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def synthetic_pdf(statement):
    """Write a PDF text stream with explicit glyph-to-Unicode mappings."""
    pdf = PdfWriter()
    page = pdf.add_blank_page(width=650, height=100)
    glyphs = {char: i for i, char in enumerate(dict.fromkeys(statement), start=1)}
    mappings = "\n".join(f"<{code:02X}> <{char.encode('utf-16-be').hex()}>"
                         for char, code in glyphs.items())
    cmap = DecodedStreamObject()
    cmap.set_data(f"{len(glyphs)} beginbfchar\n{mappings}\nendbfchar\n".encode("ascii"))
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
        NameObject("/ToUnicode"): pdf._add_object(cmap),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
    })
    stream = DecodedStreamObject()
    encoded = "".join(f"{glyphs[char]:02X}" for char in statement)
    stream.set_data(f"BT /F1 10 Tf 20 50 Td <{encoded}> Tj ET".encode("ascii"))
    page[NameObject("/Contents")] = stream
    output = io.BytesIO()
    pdf.write(output)
    return output.getvalue()


def artifact(case):
    statement = case["text"].removeprefix("statement: ")
    if case["format"] == "csv":
        output = io.StringIO(newline="")
        csv.writer(output).writerows([("recorded_at", "statement"), ("17:00", statement)])
        return output.getvalue().encode("utf-8-sig"), statement
    if case["format"] == "xlsx":
        book = Workbook()
        book.active.title = "Witness entries"
        book.active.append([statement])
        output = io.BytesIO()
        book.save(output)
        book.close()
        return output.getvalue(), statement
    return synthetic_pdf(statement), statement
