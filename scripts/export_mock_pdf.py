"""Build the static, plain-English mock-results PDF from saved scoring artifacts.

Run with an environment containing reportlab. The web app needs no PDF library.
"""
from collections import Counter
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import shutil

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak, KeepTogether

ROOT = Path(__file__).resolve().parents[1]
RESULT = ROOT / "results/mock/demo.json"
DATASET = ROOT / "data/fixtures/council-demo.json"
OUTPUT = ROOT / "output/pdf/mock-results.pdf"
PUBLIC = ROOT / "public/downloads/mock-results.pdf"

LABELS = {
    "quote": "Accuracy of quotes",
    "speaker": "Accuracy of who said what",
    "number": "Accuracy of numbers and figures",
    "decision": "Accuracy of votes and decisions",
    "unsupported": "Claims not supported by the source",
}


def explanation(metric):
    n, d = metric["numerator"], metric["denominator"]
    if not d:
        return "Not assessed (N/A). There were no claims that could be assessed in this category. This does not mean the report was error-free."
    pct = f"{n / d * 100:.1f}%"
    if metric["id"] == "unsupported":
        return f"{pct}: {n} of the {d} factual claims checked were either contradicted by the source or could not be supported by it. Lower is better."
    nouns = {"quote": "quotes", "speaker": "statements about who said what", "number": "numbers and figures", "decision": "votes and decisions"}
    return f"{pct}: The report correctly presented {n} of the {d} {nouns.get(metric['id'], 'claims')} checked."


def build():
    result = json.loads(RESULT.read_text(encoding="utf-8"))
    dataset = json.loads(DATASET.read_text(encoding="utf-8"))
    if result["kind"] != "mock" or result.get("model") is not None or dataset["kind"] != "demo":
        raise ValueError("This exporter is only for the mock demonstration, never real model results")
    fingerprint = sha256(RESULT.read_bytes() + DATASET.read_bytes() + Path(__file__).read_bytes()).hexdigest()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    ink = colors.HexColor("#202020")
    muted = colors.HexColor("#50504b")
    base = getSampleStyleSheet()
    styles = {
        "body": ParagraphStyle("Body", parent=base["BodyText"], fontName="Helvetica", fontSize=10.5, leading=15, textColor=ink, spaceAfter=8),
        "small": ParagraphStyle("Small", fontName="Helvetica", fontSize=9, leading=12, textColor=muted, spaceAfter=7),
        "title": ParagraphStyle("Title", fontName="Helvetica-Bold", fontSize=27, leading=30, textColor=ink, spaceAfter=15, alignment=TA_LEFT),
        "h2": ParagraphStyle("Heading", fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=ink, spaceBefore=10, spaceAfter=8),
        "h3": ParagraphStyle("Subheading", fontName="Helvetica-Bold", fontSize=11, leading=15, textColor=ink, spaceBefore=5, spaceAfter=4),
        "quote": ParagraphStyle("Quote", fontName="Helvetica", fontSize=11, leading=16, borderColor=ink, borderWidth=1, borderPadding=12, backColor=colors.HexColor("#f3f1e9"), spaceBefore=22, spaceAfter=24),
    }

    def p(text, style="body"):
        return Paragraph(text, styles[style])

    def safe(text):
        return escape(str(text))

    def page(canvas, doc):
        canvas.saveState()
        width, height = A4
        canvas.setFillColor(ink)
        canvas.setFont("Helvetica-Bold", 9)
        canvas.drawString(42, height - 30, "OPEN NEWSROOM AI BENCHMARK")
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(width - 42, height - 30, "MOCK RESULTS - NOT MODEL PERFORMANCE")
        canvas.setStrokeColor(colors.HexColor("#d9d8d0"))
        canvas.line(42, 38, width - 42, 38)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(42, 25, "Hand-authored demonstration. Human verification pending.")
        canvas.drawRightString(width - 42, 25, f"Page {doc.page}")
        canvas.restoreState()

    story = [
        p("Mock results, explained", "title"),
        p("<b>DEMONSTRATION ONLY.</b> This summary contains intentional errors. No AI model generated it, and no model has been evaluated or ranked. It shows how the scoring checks work."),
        p(f"<b>Meeting:</b> {safe(dataset['city'])}, {safe(dataset['meeting_date'])}. Council bill CB 120708, concerning the 2024 budget."),
        p(f"<b>Sources checked:</b> {safe(dataset['accessed_at'])}. Checks were made by the coding agent against official records. They are not human-verified pilot annotations.", "small"),
        p("The intentionally flawed summary", "h2"),
        p(safe(result["summary"].removeprefix("MOCK SUMMARY WITH INTENTIONAL ERRORS: ")), "quote"),
    ]
    counts = Counter(claim["status"] for claim in result["claims"])
    story += [p("What the checks found", "h2"), p(f"Of {len(result['claims'])} hand-selected claims, <b>{counts['contradicted']} were contradicted by the source</b> and <b>{counts['correct']} matched the reference facts</b>. {counts['uncertain']} were uncertain. This is a small, deliberately flawed example, not a measure of any model's reliability.")]
    for metric in result["metrics"]:
        story.append(KeepTogether([
            p(safe(LABELS.get(metric["id"], metric["label"])), "h3"),
            p(safe(explanation(metric))),
            p(f"{metric['uncertain']} claims were uncertain; {metric['excluded']} were not included in scoring. These are outside the checked total.", "small"),
        ]))
    story += [PageBreak(), p("Check each claim against the source", "title")]
    facts = {fact["id"]: fact for fact in dataset["facts"]}
    for index, claim in enumerate(result["claims"], 1):
        fact = facts.get(claim.get("fact_id"))
        evidence = claim.get("evidence") or {}
        status = {"correct": "Supported by the reference fact", "contradicted": "Contradicted by the source", "uncertain": "Uncertain - needs review"}.get(claim["status"], claim["status"])
        parts = [p(f"{index}. {safe(status)}", "h2"), p(f"<b>Mock report says:</b> {safe(claim['text'])}")]
        if fact:
            parts += [p(f"<b>Reference fact:</b> {safe(fact['subject'])}: <b>{safe(fact['expected'])}</b>."), p(f"<b>Where to check:</b> {safe(evidence.get('locator', fact['locator']))}")]
        if evidence.get("source_url"):
            parts += [p(f'<link href="{safe(evidence["source_url"])}" color="#4f347e"><u>Open the official legislative record</u></link>')]
        story.append(KeepTogether(parts + [Spacer(1, 6)]))
    story += [
        p("What these results cannot tell you", "h2"),
        p("The checks compare hand-mapped decisions and numerical claims with saved reference facts. They do not independently assess arbitrary prose. Quotes, speaker identities and unsupported claims were not assessed in this example. Missing evidence is not automatically proof that a claim is false or fabricated."),
        p("The five evaluation categories remain provisional. There is no overall score or model recommendation. The real pilot will need permissible frozen inputs, human-verified facts, reviewed judgments and clearly identified model versions and test dates."),
        p("Official source links", "h2"),
    ]
    for label, url in zip(["Seattle City Clerk: CB 120708 legislative record", "Seattle City Council: November 21, 2023 meeting"], dataset["sources"]):
        story += [p(f'<link href="{safe(url)}" color="#4f347e"><u>{safe(label)}</u></link>', "small")]
    story += [p(f"<b>Reproducibility:</b> Saved example {safe(result['report_id'])}; reference set {safe(result['dataset_id'])}; evaluation criteria {safe(result['category_version'])}. The developer JSON/CSV artifacts remain in the project for replaying the checks.", "small")]
    doc = SimpleDocTemplate(str(OUTPUT), pagesize=A4, leftMargin=42, rightMargin=42, topMargin=54, bottomMargin=52, title="Mock results explained - Open Newsroom AI Benchmark", author="Open Newsroom AI Benchmark", subject=f"MOCK ONLY; source-sha256:{fingerprint}", pageCompression=1)
    doc.build(story, onFirstPage=page, onLaterPages=page)
    PUBLIC.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(OUTPUT, PUBLIC)
    print(f"Mock-only PDF: {PUBLIC}")


if __name__ == "__main__":
    build()
