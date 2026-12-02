from pathlib import Path
import json
import io
from reportlab.pdfgen import canvas
from reportlab.lib.utils import simpleSplit
import fitz

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "resumes"
OUTPUT.mkdir(exist_ok=True)
cases = json.loads((HERE / "resume_cases.json").read_text(encoding="utf-8"))

def draw(pdf, item):
    ident, name, internship, contribution, project, skills = item
    pdf.setTitle(f"{ident} Synthetic Resume")
    y = 800
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(45, y, name)
    y -= 25
    pdf.setFont("Helvetica", 9)
    pdf.drawString(45, y, f"{ident.lower()}@example.test | github.com/example/{ident.lower()}")
    y -= 34
    sections = [
        ("Profile", "Computer Science student interested in software products and collaborative engineering."),
        ("Skills", skills),
        ("Internship Experience", internship + "\n" + contribution),
        ("Project Work", project),
        ("Leadership and Extracurriculars", "Helped coordinate a student developer meetup and prepared event notes."),
        ("Education", "B.E. Computer Science, Fictional Institute (2024-2028)"),
    ]
    for title, body in sections:
        pdf.setFont("Helvetica-Bold", 12)
        pdf.drawString(45, y, title)
        y -= 18
        pdf.setFont("Helvetica", 10)
        for paragraph in body.split("\n"):
            for line in simpleSplit(paragraph, "Helvetica", 10, 505):
                pdf.drawString(45, y, line)
                y -= 15
        y -= 20
    pdf.showPage()
    pdf.save()

for item in cases:
    ident = item[0]
    path = OUTPUT / f"{ident}.pdf"
    if ident == "FH20":
        pdf = canvas.Canvas(str(path), pagesize=(595, 842))
        pdf.showPage()
        pdf.save()
    elif ident in {"FH18", "FH19"}:
        stream = io.BytesIO()
        draw(canvas.Canvas(stream, pagesize=(595, 842)), item)
        original = fitz.open(stream=stream.getvalue(), filetype="pdf")
        pixmap = original[0].get_pixmap(matrix=fitz.Matrix(1.7, 1.7), alpha=False)
        image_pdf = fitz.open()
        page = image_pdf.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=pixmap.tobytes("png"))
        image_pdf.save(str(path))
        image_pdf.close()
        original.close()
    else:
        draw(canvas.Canvas(str(path), pagesize=(595, 842)), item)
    with fitz.open(path) as document:
        text = document[0].get_text("text").strip()
        assert bool(text) == (ident not in {"FH18", "FH19", "FH20"}), ident
print(f"Generated {len(cases)} PDFs in {OUTPUT}")
