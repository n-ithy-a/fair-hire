from pathlib import Path
import io
import json
import csv
import re
import zipfile
import fitz
from PIL import Image
from reportlab.pdfgen import canvas
from reportlab.lib.utils import simpleSplit

BASE = Path(__file__).resolve().parent
OUT = BASE / 'resumes'
OUT.mkdir(exist_ok=True)
CASES = json.loads((BASE / 'resume_cases.json').read_text())

# Extra detail varies across applicants; none of these fields is a screening label.
DETAIL = {
'FH01': ('Wrote request validation and test fixtures for partial updates to the order service.', 'Order Throttle', 'Used Redis counters and expiry to cap requests per user; documented race conditions found under load.', 'Student Mentor, Code Club | Helped peers review Java debugging exercises.'),
'FH02': ('Compared query plans before and after indexing with an exported test dataset.', 'Delivery Queue', 'Tracked retry attempts in PostgreSQL and tested worker restarts with a local queue.', 'Volunteer, Open Source Day | Helped organize beginner issue triage.'),
'FH03': ('Reviewed misclassified support cases with an operations teammate and revised the label guide.', 'Ticket Evidence Explorer', 'Stored source snippets alongside retrieval results and exposed uncertain answers for reviewer correction.', 'Peer Tutor | Led Python lab help sessions twice a month.'),
'FH04': ('Added tests for two simultaneous purchases of the final item in inventory.', 'Order Event Ledger', 'Used event IDs and a unique database key to handle duplicate deliveries during worker restart.', 'Member, Computing Society | Helped run a campus hack day.'),
'FH05': ('Paired with a senior engineer to trace audit events from API request to database entry.', 'Admin Access Gateway', 'Mapped route permissions to roles and wrote tests for expired and malformed tokens.', 'Volunteer, Tech Literacy Club | Conducted two introductory web workshops.'),
'FH06': ('Prepared sponsor outreach lists and tracked responses across three campus events.', 'Technology Newsletter', 'Edited a four-part series on software infrastructure for the student club mailing list.', 'Events Coordinator | Managed venue logistics for a coding meetup.'),
'FH07': ('Reviewed UI changes with the design lead and filed browser compatibility issues.', 'Spring Store API', 'Followed the course exercises for catalog routes, database configuration and Postman requests.', 'Design Club Volunteer | Helped prepare event posters.'),
'FH08': ('Used the team issue tracker to log navigation defects and reproduce them on two devices.', 'Payment Events Architecture', 'Compared asynchronous and synchronous payment flows in a group presentation.', 'Mobile App Club | Coordinated a design review.'),
'FH09': ('Compiled weekly issue categories and updated a dashboard for operations meetings.', 'AI Screening Concept', 'Designed prototype screens in Figma and presented a proposed applicant journey.', 'Student Council | Collected feedback from orientation participants.'),
'FH10': ('Documented the query plan and compared response times before requesting the index change.', 'Redis Cache Rollout', 'Prepared benchmark charts and presented the release notes at the intern demo.', 'Programming Club | Helped host a SQL study group.'),
'FH11': ('Adjusted page layout after testing on small screens and shared the preview for review.', 'Distributed Systems Seminar', 'Presented trade-offs between replicated and partitioned stores with a reading list.', 'Photography Society | Maintained the event calendar.'),
'FH12': ('Joined sprint planning and reviewed API incidents with the service team.', 'Customer Insights Service', 'Worked with classmates on a Kafka and Redis prototype for product feedback.', 'Developer Circle | Participated in monthly project reviews.'),
'FH13': ('Supported issue triage and participated in the API release retrospective.', 'Course Recommendation App', 'Worked in a four-person group on a demo for elective suggestions.', 'Teaching Assistant | Supported an introductory Python lab.'),
'FH14': ('Helped the team prepare release checklists and service health reports.', 'Internal Login Flow', 'Collaborated with peers on an authentication proof of concept for staff users.', 'Cybersecurity Club | Organized a guest talk.'),
'FH15': ('Attended integration reviews and verified migrated routes against sample requests.', 'Task Processing Worker', 'Contributed to a team prototype for processing scheduled tasks.', 'Community Volunteer | Helped at a weekend coding camp.'),
'FH16': ('Reviewed customer issue categories with the product team during model experiments.', 'Support Routing Classifier', 'Shared the group project at a student research showcase.', 'Data Science Club | Helped coordinate a model evaluation workshop.'),
'FH17': ('Joined incident reviews and monitored dashboard trends during the internship.', 'Event Processing Platform', 'Worked with a student team on a service architecture demonstration.', 'Computing Society | Mentored first-year project teams.'),
'FH18': ('Added transaction tests after investigating a duplicate insert in a staging run.', 'Retry Job Service', 'Implemented a job key and checked 300 replays against persisted records.', 'Peer Mentor | Led weekly Java problem-solving sessions.'),
'FH19': ('Wrote a load script to compare response times across two API versions.', 'Token Guard', 'Implemented middleware for invalid and expired tokens and documented the test cases.', 'Web Club | Organized a campus API workshop.'),
}
CITIES=['Chennai','Coimbatore','Bengaluru','Kochi','Hyderabad','Pune','Madurai','Mysuru','Jaipur','Mumbai']
INSTITUTES=['South Coast Institute of Technology','Riverbend College of Engineering','Cedar Valley Institute of Technology','Harbor School of Computing','Eastern Plains Engineering College','Hillview Institute of Technology','Marina College of Engineering','Western Lake University']


def line(pdf, text, y, font='Helvetica', size=9.5, indent=48):
    pdf.setFont(font, size)
    for part in simpleSplit(text, font, size, 500-(indent-48)):
        pdf.drawString(indent, y, part)
        y -= 13.5
    return y


def section(pdf, title, y):
    y -= 12
    pdf.setStrokeColorRGB(.27,.42,.58)
    pdf.line(48,y+5,548,y+5)
    pdf.setFont('Helvetica-Bold',10)
    pdf.drawString(48,y-8,title.upper())
    return y-24


def make_page(pdf, row, idx):
    ident,name,intern,contribution,project,skills=row
    ex,project_title,project_extra,activity=DETAIL[ident]
    pdf.setTitle(f'{name} - Resume')
    y=804
    pdf.setFont('Helvetica-Bold',17)
    pdf.drawCentredString(298,y,name)
    y-=19
    pdf.setFont('Helvetica',8.7)
    contact=f'{CITIES[idx%len(CITIES)]}  |  {name.lower().replace(" ",".")}@example.test  |  github.com/sample/{name.lower().replace(" ","")}'
    pdf.drawCentredString(298,y,contact)
    y-=20
    y=section(pdf,'Education',y)
    y=line(pdf,f'B.E. Computer Science and Engineering  |  Expected May 2028',y,'Helvetica-Bold',9.5)
    y=line(pdf,INSTITUTES[idx%len(INSTITUTES)],y)
    courses=[
        'Data Structures, Database Systems, Computer Networks, Object-Oriented Programming',
        'Algorithms, Operating Systems, Web Development, Software Engineering',
        'Programming Languages, Database Management, Networks, Discrete Mathematics',
    ][idx%3]
    y=line(pdf,'Coursework: '+courses,y)
    y=section(pdf,'Technical Skills',y)
    y=line(pdf,skills,y)
    y=section(pdf,'Experience',y)
    if '|' not in intern:
        intern += ' | Jun-Jul 2026'
    y=line(pdf,intern,y,'Helvetica-Bold')
    for bullet in [contribution,ex]:
        y=line(pdf,'- '+bullet,y,indent=57)
        y-=3
    y=section(pdf,'Projects',y)
    y=line(pdf,project_title+'  |  2026',y,'Helvetica-Bold')
    # Some cases intentionally use the project description itself as the first bullet.
    y=line(pdf,'- '+project,y,indent=57)
    y=line(pdf,'- '+project_extra,y,indent=57)
    y=section(pdf,'Activities',y)
    y=line(pdf,activity,y)
    assert y>60,(ident,y)
    pdf.showPage()
    pdf.save()

def make_two_column(pdf, row, idx):
    ident,name,intern,contribution,project,skills=row
    ex,project_title,project_extra,activity=DETAIL[ident]
    pdf.setTitle(f'{name} - Resume')
    pdf.setFont('Helvetica-Bold',17)
    pdf.drawString(42,800,name)
    pdf.setFont('Helvetica',8.5)
    pdf.drawString(42,781,f'{CITIES[idx%len(CITIES)]} | {name.lower().replace(" ",".")}@example.test | github.com/sample/{name.lower().replace(" ","")}')
    pdf.setStrokeColorRGB(.27,.42,.58)
    pdf.line(42,768,550,768)
    # A conventional student resume with a narrow sidebar and a wider experience column.
    def block(title, y, items, x, width):
        pdf.setFont('Helvetica-Bold',10);pdf.drawString(x,y,title.upper());y-=19
        for value in items:
            pdf.setFont('Helvetica',9)
            for part in simpleSplit(value,'Helvetica',9,width):
                pdf.drawString(x,y,part);y-=13
            y-=9
        return y-17
    block('Education',744,['B.E. Computer Science and Engineering','Expected May 2028',INSTITUTES[idx%len(INSTITUTES)]],42,145)
    block('Skills',600,[skills,'Python, Git, Linux'],42,145)
    block('Activities',460,[activity],42,145)
    right=block('Experience',744,[intern+' | Jun-Jul 2026',contribution,ex],218,330)
    block('Projects',right,[project_title+' | 2026',project,project_extra],218,330)
    pdf.showPage();pdf.save()

for idx,row in enumerate(CASES):
    ident=row[0];p=OUT/f'{ident}.pdf'
    if ident=='FH20':
        pdf=canvas.Canvas(str(p),pagesize=(595,842));pdf.showPage();pdf.save()
    elif ident in ('FH18','FH19'):
        stream=io.BytesIO();make_page(canvas.Canvas(stream,pagesize=(595,842)),row,idx)
        src=fitz.open(stream=stream.getvalue(),filetype='pdf')
        pix=src[0].get_pixmap(matrix=fitz.Matrix(2,2),alpha=False)
        image=Image.frombytes('RGB',(pix.width,pix.height),pix.samples)
        compressed=io.BytesIO()
        image.save(compressed,format='JPEG',quality=87,optimize=True)
        dst=fitz.open();page=dst.new_page(width=595,height=842)
        page.insert_image(page.rect,stream=compressed.getvalue())
        dst.save(p);src.close();dst.close()
    else:
        pdf=canvas.Canvas(str(p),pagesize=(595,842))
        if ident=='FH13': make_two_column(pdf,row,idx)
        else: make_page(pdf,row,idx)

with (BASE/'labels.csv').open('w',newline='') as f:
    w=csv.writer(f)
    w.writerow(['id','group','split','expected_decision','expected_reason','extraction_status'])
    holdout={'FH04','FH05','FH09','FH11','FH16','FH19'}
    group_for=lambda n: 'valid' if n<=5 else 'misleading' if n<=11 else 'ambiguous' if n<=17 else 'image_only' if n<=19 else 'blank'
    for row in CASES:
        ident=row[0];n=int(ident[2:]);group=group_for(n)
        decision='ADVANCE' if n<=5 else 'REVIEW' if n==10 or 12<=n<=17 else 'REJECT' if 6<=n<=11 else 'REVIEW_PARSE'
        reason={
        'ADVANCE':'Technical internship, programming implementation, and owned backend/AI/security project are supported.',
        'REJECT':'Readable resume does not establish all mandatory technical internship and owned project requirements.',
        'REVIEW':'Relevant work is described, but individual contribution to the mandatory project remains unclear.',
        'REVIEW_PARSE':'No selectable text; OCR or resubmission and review required.'}[decision]
        w.writerow([ident,group,'holdout' if ident in holdout else 'development',decision,reason,'NO_TEXT' if n>=18 else 'TEXT_OK'])

zip_path=BASE.parent/'fair-hire-20-synthetic-resumes-v3.zip'
rubric_path=BASE/'rubric_v1.md'
if not rubric_path.exists():
    rubric_path=BASE.parent/'docs'/'rubric-v1.md'
with zipfile.ZipFile(zip_path,'w',zipfile.ZIP_DEFLATED) as z:
    z.write(rubric_path,'rubric_v1.md')
    for p in [BASE/'README.md',BASE/'labels.csv',BASE/'resume_cases.json',BASE/'generate_resumes.py',*sorted(OUT.glob('FH*.pdf'))]:
        z.write(p,p.relative_to(BASE))
print(zip_path)
