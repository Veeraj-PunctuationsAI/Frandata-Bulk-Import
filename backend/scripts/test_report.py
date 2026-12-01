"""
Build a readable HTML summary from a pytest JUnit XML file.

Usage (from backend/):
    .venv/Scripts/python -m pytest --junitxml=reports/junit.xml
    .venv/Scripts/python scripts/test_report.py reports/junit.xml reports/test_summary.html
"""
from __future__ import annotations

import html
import re
import sys
import xml.etree.ElementTree as ET
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

AREAS = OrderedDict([
    ("tests.matching.test_unit_address_rules", "Unit address rules (Decision Matrix 1-50)"),
    ("tests.matching.test_rule_scores", "Rule scores, boundaries & reachability"),
    ("tests.matching.test_decision_matrix", "Decision Matrix replay"),
    ("tests.matching.test_signals", "Signals & normalisation"),
    ("tests.matching.test_ai", "AI gate, resolution & parsing"),
    ("tests.matching.test_hq_and_partial_rules", "HQ rules & partial-update rules"),
    ("tests.services.test_file_validator", "Upload validation"),
    ("tests.services.test_standards", "Data standards (clean_*)"),
    ("tests.services.test_score_filters", "Score filters"),
    ("tests.services.test_apply_writers", "Apply / write-back"),
    ("tests.api.test_rbac", "API permissions (RBAC)"),
    ("tests.api.test_review_api", "Review API"),
    ("tests.api.test_imports", "Imports API (existing)"),
    ("tests.tasks.test_partial_processors", "Partial-update processors"),
    ("tests.tasks.test_import_helpers", "Import helpers"),
    ("tests.tasks.test_apply_task", "Apply task (existing)"),
    # Playwright E2E (classname is the spec file)
    ("auth.spec.ts", "E2E · Login & session"),
    ("rbac.spec.ts", "E2E · Role-based access"),
    ("upload.spec.ts", "E2E · Upload & import"),
    ("projects.spec.ts", "E2E · Projects, records & apply"),
    ("live.spec.ts", "E2E · Live smoke (real environment)"),
])


def module_of(classname: str) -> str:
    if classname in AREAS:
        return classname
    parts = classname.split(".")
    for i in range(len(parts), 0, -1):
        cand = ".".join(parts[:i])
        if cand in AREAS:
            return cand
    return ".".join(p for p in parts if not p[:1].isupper())


def parse(path: Path):
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    tests = []
    for tc in root.iter("testcase"):
        mod = module_of(tc.get("classname", ""))
        cls = tc.get("classname", "")[len(mod) + 1:]
        name = (cls + "::" if cls else "") + tc.get("name", "")
        status, detail = "passed", ""
        fail = tc.find("failure") if tc.find("failure") is not None else tc.find("error")
        skip = tc.find("skipped")
        if fail is not None:
            status = "failed"
            detail = (fail.get("message") or "") + "\n" + (fail.text or "")
        elif skip is not None:
            status = "xfail" if skip.get("type") == "pytest.xfail" else "skipped"
            detail = skip.get("message") or ""
        tests.append({"module": mod, "name": name, "status": status, "detail": detail.strip(),
                      "time": float(tc.get("time") or 0)})
    first = suites[0] if suites else root
    total_time = root.get("time") or sum(float(s.get("time") or 0) for s in suites)
    meta = {"timestamp": (first.get("timestamp") or "").replace("Z", "+00:00"), "time": float(total_time or 0)}
    return tests, meta


def bug_kind(reason: str) -> str:
    return "Matrix divergence" if "MATRIX DIVERGENCE" in reason else "Code defect"


_PREFIX = re.compile(r"^(?:reason:\s*)?(?:DEFECT(?:\s*\([^)]*\))?|MATRIX DIVERGENCE)\s*:\s*")


def strip_prefix(reason: str) -> str:
    return _PREFIX.sub("", reason.strip())


def short(text: str, n: int = 400) -> str:
    text = re.sub(r"^(reason:\s*)", "", text.strip())
    return text if len(text) <= n else text[: n - 1] + "…"


def failure_line(detail: str) -> str:
    for line in detail.splitlines():
        if line.startswith("E ") or "Error" in line or "assert" in line:
            return line.lstrip("E ").strip()
    return detail.splitlines()[0] if detail else ""


def render(tests, meta) -> str:
    total = len(tests)
    count = lambda s, ts=tests: sum(t["status"] == s for t in ts)
    passed, xfail, failed, skipped = count("passed"), count("xfail"), count("failed"), count("skipped")
    executed = passed + failed
    rate = (passed / executed * 100) if executed else 0
    ts = meta["timestamp"]
    try:
        ts = datetime.fromisoformat(ts).strftime("%d %b %Y, %H:%M")
    except ValueError:
        pass

    order = list(AREAS) + sorted({t["module"] for t in tests} - set(AREAS))
    groups = [(m, [t for t in tests if t["module"] == m]) for m in order]
    groups = [(m, g) for m, g in groups if g]

    suite_name = ("frontend E2E suite (Playwright, headless)"
                  if any(t["module"].endswith(".spec.ts") for t in tests) else "backend pytest suite")
    e = html.escape
    rows = []
    for m, g in groups:
        p, x, f = count("passed", g), count("xfail", g), count("failed", g)
        pct = p / (p + f) * 100 if (p + f) else 100
        rows.append(
            f"<tr><td>{e(AREAS.get(m, m))}<div class='sub'>{e(m.replace('.', '/'))}.py</div></td>"
            f"<td class='num'>{len(g)}</td><td class='num ok'>{p}</td><td class='num warn'>{x or '–'}</td>"
            f"<td class='num {'bad' if f else ''}'>{f or '–'}</td>"
            f"<td><div class='bar'><span style='width:{pct:.1f}%'></span></div></td></tr>")

    fails = [t for t in tests if t["status"] == "failed"]
    fail_html = "".join(
        f"<li><div class='tname'>{e(t['name'])}</div><div class='sub'>{e(AREAS.get(t['module'], t['module']))}</div>"
        f"<pre>{e(short(failure_line(t['detail']), 300))}</pre></li>" for t in fails
    ) or "<p class='muted'>No failures.</p>"

    bugs = [t for t in tests if t["status"] == "xfail"]
    bug_rows = "".join(
        f"<tr><td><span class='pill {'pill-matrix' if bug_kind(t['detail']) == 'Matrix divergence' else 'pill-bug'}'>"
        f"{bug_kind(t['detail'])}</span></td><td><div class='tname'>{e(t['name'])}</div>"
        f"<div class='sub'>{e(AREAS.get(t['module'], t['module']))}</div></td>"
        f"<td>{e(short(strip_prefix(t['detail'])))}</td></tr>"
        for t in sorted(bugs, key=lambda t: (bug_kind(t["detail"]), t["module"]))
    )

    details = []
    for m, g in groups:
        items = "".join(
            f"<li><span class='dot {t['status']}'></span><span class='tname'>{e(t['name'])}</span>"
            f"<span class='muted t'>{t['time']*1000:.0f} ms</span></li>" for t in g)
        details.append(f"<details><summary>{e(AREAS.get(m, m))} <span class='muted'>({len(g)})</span></summary>"
                       f"<ul class='all'>{items}</ul></details>")

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Test Run Report</title>
<style>
:root {{ --bg:#f7f7f5; --card:#fff; --ink:#1d1d1b; --muted:#6b6b66; --line:#e4e3de;
  --ok:#2f7d4f; --okbg:#e3f1e8; --warn:#9a6a00; --warnbg:#fbf0d6; --bad:#b3261e; --badbg:#fbe4e2;
  --mx:#3a5ba8; --mxbg:#e3eafa; }}
@media (prefers-color-scheme: dark) {{ :root:not([data-theme="light"]) {{ --bg:#161615; --card:#1f1f1d; --ink:#ecebe6;
  --muted:#9d9c95; --line:#33322f; --ok:#6cc391; --okbg:#1f3328; --warn:#e3b24f; --warnbg:#3a2f15;
  --bad:#f08a80; --badbg:#3d1f1c; --mx:#93adf0; --mxbg:#1e2740; }} }}
* {{ box-sizing:border-box }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif }}
main {{ max-width:1100px; margin:0 auto; padding:32px 16px 64px }}
h1 {{ font-size:26px; margin:0 0 4px }} h2 {{ font-size:18px; margin:36px 0 12px }}
.muted,.sub {{ color:var(--muted) }} .sub {{ font-size:12px }}
.kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(160px,1fr)); gap:12px; margin-top:20px }}
.kpi {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px }}
.kpi b {{ display:block; font-size:28px; font-variant-numeric:tabular-nums }}
.kpi.ok b {{ color:var(--ok) }} .kpi.warn b {{ color:var(--warn) }} .kpi.bad b {{ color:var(--bad) }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:10px; overflow-x:auto }}
table {{ width:100%; border-collapse:collapse }}
th,td {{ text-align:left; padding:10px 12px; border-bottom:1px solid var(--line); vertical-align:top }}
th {{ font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); font-weight:600 }}
tr:last-child td {{ border-bottom:0 }}
.num {{ text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap }}
.ok {{ color:var(--ok) }} .warn {{ color:var(--warn) }} .bad {{ color:var(--bad) }}
.bar {{ height:8px; min-width:80px; background:var(--badbg); border-radius:4px; overflow:hidden }}
.bar span {{ display:block; height:100%; background:var(--ok) }}
.pill {{ font-size:12px; padding:2px 8px; border-radius:999px; white-space:nowrap }}
.pill-bug {{ background:var(--warnbg); color:var(--warn) }} .pill-matrix {{ background:var(--mxbg); color:var(--mx) }}
.tname {{ font-family:ui-monospace,Consolas,monospace; font-size:13px; word-break:break-word }}
ul.fails {{ list-style:none; padding:0; margin:0 }}
ul.fails li {{ background:var(--card); border:1px solid var(--line); border-left:4px solid var(--bad); border-radius:8px; padding:10px 14px; margin-bottom:10px }}
pre {{ background:var(--badbg); color:var(--ink); padding:8px 10px; border-radius:6px; white-space:pre-wrap; word-break:break-word; margin:8px 0 0; font-size:12px }}
details {{ background:var(--card); border:1px solid var(--line); border-radius:8px; margin-bottom:8px }}
summary {{ cursor:pointer; padding:10px 14px; font-weight:600 }}
ul.all {{ list-style:none; margin:0; padding:0 14px 10px }}
ul.all li {{ display:flex; gap:8px; align-items:baseline; padding:3px 0; border-top:1px solid var(--line) }}
ul.all .t {{ margin-left:auto; font-size:12px; white-space:nowrap }}
.dot {{ width:8px; height:8px; border-radius:50%; flex:none; transform:translateY(-1px) }}
.dot.passed {{ background:var(--ok) }} .dot.xfail {{ background:var(--warn) }} .dot.failed {{ background:var(--bad) }} .dot.skipped {{ background:var(--muted) }}
.legend span {{ margin-right:14px; font-size:13px }}
</style></head>
<body><main>
<h1>Test run report</h1>
<div class="muted">FRANdata Bulk Import Tool · {suite_name} · {e(ts)} · {meta['time']:.1f}s</div>

<div class="kpis">
  <div class="kpi"><span class="muted">Total tests</span><b>{total}</b></div>
  <div class="kpi ok"><span class="muted">Passed</span><b>{passed}</b></div>
  <div class="kpi warn"><span class="muted">Known bugs (xfail)</span><b>{xfail}</b></div>
  <div class="kpi bad"><span class="muted">Failed</span><b>{failed}</b></div>
  <div class="kpi"><span class="muted">Pass rate (excl. known bugs)</span><b>{rate:.1f}%</b></div>
</div>
{f"<p class='muted'>{skipped} skipped.</p>" if skipped else ""}

<h2>Results by area</h2>
<div class="card"><table>
<tr><th>Area</th><th class="num">Tests</th><th class="num">Passed</th><th class="num">Known bugs</th><th class="num">Failed</th><th>Pass rate</th></tr>
{''.join(rows)}
</table></div>

<h2>Failures ({failed})</h2>
<ul class="fails">{fail_html}</ul>

<h2>Known bugs and matrix divergences ({xfail})</h2>
<p class="muted">Each test asserts the correct behaviour and is marked as an expected failure. When the code is fixed the test passes, pytest reports it as XPASS, and the marker should be removed.</p>
<div class="card"><table>
<tr><th>Type</th><th>Test</th><th>What is wrong</th></tr>
{bug_rows}
</table></div>

<h2>All tests</h2>
<div class="legend muted"><span><span class="dot passed" style="display:inline-block"></span> passed</span>
<span><span class="dot xfail" style="display:inline-block"></span> known bug</span>
<span><span class="dot failed" style="display:inline-block"></span> failed</span></div>
{''.join(details)}
</main></body></html>
"""


def main():
    src = Path(sys.argv[1] if len(sys.argv) > 1 else "reports/junit.xml")
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "reports/test_summary.html")
    tests, meta = parse(src)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(tests, meta), encoding="utf-8")
    print(f"Wrote {out} ({len(tests)} tests)")


if __name__ == "__main__":
    main()
