"""Render the briefing (HTML for the PDF, and a shorter HTML/plain body for the email)."""
from __future__ import annotations

from html import escape
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from jobportal import __version__
from jobportal.config import PROJECT_ROOT

VERDICT_COLORS = {"Strong match": "#16a34a", "Good match": "#65a30d", "Stretch": "#d97706", "Weak match": "#94a3b8"}
SPONSOR_STYLES = {"posting": ("#166534", "#dcfce7"), "history": ("#1e40af", "#dbeafe"), "unknown": ("#92400e", "#fef3c7"),
                  "ead": ("#166534", "#dcfce7")}


def unique_path(folder: Path, stem: str, suffix: str) -> Path:
    """folder/stem+suffix, or 'stem (2)', 'stem (3)'... so an earlier file is never overwritten."""
    path, n = folder / f"{stem}{suffix}", 2
    while path.exists():
        path = folder / f"{stem} ({n}){suffix}"
        n += 1
    return path


def score_color(score) -> str:
    if score is None:
        return "#94a3b8"
    return "#16a34a" if score >= 85 else "#65a30d" if score >= 70 else "#d97706" if score >= 50 else "#94a3b8"


def render_briefing(ctx: dict) -> str:
    env = Environment(loader=FileSystemLoader(str(PROJECT_ROOT / "templates")),
                      autoescape=select_autoescape(["html", "j2"]))
    env.globals.update(score_color=score_color, sponsor_styles=SPONSOR_STYLES, verdict_colors=VERDICT_COLORS)
    return env.get_template("briefing.html.j2").render(version=__version__, **ctx)


def email_subject(ctx: dict) -> str:
    n, strong = ctx["counts"]["new"], ctx["counts"].get("strong", 0)
    b = ctx.get("brief") or {}
    noun, who = b.get("job_noun") or "Salesforce job", b.get("subject_prefix") or ""
    if not n:
        return f"💼 {ctx['date_short']} — {who}no new {noun}s today"
    extra = f" ({strong} strong match{'es' if strong != 1 else ''})" if ctx.get("analysis") else ""
    return f"💼 {ctx['date_short']} — {who}{n} new {noun}{'s' if n != 1 else ''}{extra}"


def email_body(ctx: dict, top: int = 6) -> tuple[str, str]:
    """(html, plain) — the headline, the best few matches (with salary and links), earlier matches still open,
    and the counts. The PDF has the rest."""
    a = ctx.get("analysis") or {}
    td = "padding:6px 8px;border-bottom:1px solid #eee;vertical-align:top"
    head = (f"<tr style='background:#f8fafc;font-size:11px;color:#475569'><th style='{td}'>Resume match</th><th style='{td};text-align:left'>Job</th>"
            f"<th style='{td};text-align:left'>Work mode</th><th style='{td};text-align:left'>Salary</th>"
            f"<th style='{td};text-align:left'>Next step</th></tr>")
    mode_colors = {"Remote": "#047857", "Hybrid": "#1d4ed8", "On-site": "#475569"}

    def mode_cell(j):
        m = j.get("work_mode") or "Not stated"
        return f"<td style='{td};white-space:nowrap;font-size:12px;font-weight:700;color:{mode_colors.get(m, '#94a3b8')}'>{escape(m)}</td>"

    def salary_cell(j):
        s = j.get("salary")
        return (f"<td style='{td};white-space:nowrap;font-weight:700;color:#065f46'>{escape(s)}</td>" if s
                else f"<td style='{td};color:#94a3b8'>Not stated</td>")

    rows_html, rows_txt = [], []
    for j in ctx["scored"][:top]:
        ai = j.get("ai") or {}
        score = ai.get("fit_score")
        rows_html.append(
            f"<tr><td style='{td};text-align:center'>"
            f"<b style='color:#fff;background:{score_color(score)};border-radius:6px;padding:2px 7px'>{score if score is not None else '–'}</b></td>"
            f"<td style='{td}'><a href='{escape(j.get('url') or '')}'><b>{escape(j['title'])}</b></a>"
            f"<br><span style='color:#475569'>{escape(j['company'])} · {escape(j.get('location') or '')}</span>"
            f"<br><span style='font-size:12px;color:#334155'>{escape(ai.get('one_line', ''))}</span></td>"
            + mode_cell(j) + salary_cell(j) +
            f"<td style='{td};font-size:12px'>{escape(ai.get('apply_priority', ''))}"
            f"<br><span style='color:#64748b'>{escape(j['sponsor']['label'])}</span></td></tr>")
        rows_txt.append(f"[resume match {score if score is not None else '-'}/100] {j['title']} — {j['company']} ({j.get('location')})"
                        f" — {j.get('work_mode') or 'work mode not stated'} — {j.get('salary') or 'salary not stated'}\n    {j.get('url')}")
    open_html, open_txt = [], []
    for j in ctx.get("still_open") or []:
        score = (j.get("seen") or {}).get("fit_score")
        open_html.append(
            f"<tr><td style='{td};text-align:center'><b>{escape(str(score or '–'))}</b></td>"
            f"<td style='{td}'><a href='{escape(j.get('url') or '')}'>{escape(j['title'])}</a>"
            f"<br><span style='color:#475569'>{escape(j['company'])} · {escape(j.get('location') or '')}</span></td>"
            + mode_cell(j) + salary_cell(j) +
            f"<td style='{td};font-size:12px;color:#64748b'>first seen {escape((j.get('seen') or {}).get('first_seen', ''))}</td></tr>")
        open_txt.append(f"[{score}] {j['title']} — {j['company']} — {j.get('work_mode') or 'work mode not stated'} — {j.get('salary') or 'salary not stated'}\n    {j.get('url')}")
    c = ctx["counts"]
    b = ctx.get("brief") or {}
    counts = (f"{c['new']} new · {c['scored']} {b.get('evidence_label') or 'with H-1B evidence'} · "
              + (f"{c['unverified']} without H-1B evidence (not shown) · " if c.get("unverified") else "")
              + f"{c['no_sponsor']} {b.get('restricted_label') or 'said no sponsorship'} (hidden) · "
              f"{c['still_open']} earlier matches still open")
    banner = ("<p style='background:#fef2f2;border:2px dashed #ef4444;color:#991b1b;padding:8px;font-weight:700'>"
              "DEMO RUN — made-up jobs and a sample analysis.</p>") if ctx.get("demo") else ""
    table = "<table style='border-collapse:collapse;width:100%;font-size:13px'>{}</table>"
    html = (f"<div style='font-family:-apple-system,Segoe UI,Arial,sans-serif;color:#1e293b;max-width:760px'>{banner}"
            f"<h2 style='margin:0 0 6px'>{escape(a.get('headline') or email_subject(ctx))}</h2>"
            f"<p>{escape(a.get('summary', ''))}</p>"
            + (table.format(head + "".join(rows_html)) if rows_html else "")
            + (f"<h3 style='margin:16px 0 6px;font-size:14px'>Earlier good matches, still open</h3>"
               + table.format(head.replace(">Next step<", ">Seen<") + "".join(open_html)) if open_html else "")
            + f"<p style='font-size:12px;color:#64748b'>{escape(counts)}</p>"
            f"<p style='font-size:12px;color:#64748b'>Full briefing (every job, why you fit, gaps, resume tips, "
            f"interview prep) is in the attached PDF.{' Claude cost ≈ $' + format(ctx['cost_usd'], '.2f') if ctx.get('cost_usd') else ''}</p></div>")
    plain = "\n".join([a.get("headline") or email_subject(ctx), a.get("summary", ""), "", *rows_txt,
                        *(["", "Earlier good matches, still open:", *open_txt] if open_txt else []), "", counts])
    return html, plain
