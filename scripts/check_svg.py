"""Layout checks for hand-placed SVG diagrams. Stdlib only.

Renders each docs/**/*.svg in headless Chrome/Edge with every font forced to
the bundled Liberation Sans (scripts/fonts, SIL OFL), which has Arial's
metrics: the fallback readers get on macOS/Linux/mobile GitHub, where the
Segoe UI the file asks for does not exist. The font is bundled, not taken
from the system, because system Arial differs by OS: Windows renders Arial
at weight 800 as Arial Black, about 16% wider. Measures with getBBox() /
getPointAtLength(). Flags three defect classes:
  (a) a <text> overflows the smallest <rect> that contains its anchor point,
      or overflows the canvas
  (b) a <text> bbox is crossed by a stroked line, path or rect border
  (c) two <text> bboxes overlap

Usage: python scripts/check_svg.py [repo_root]
Exit code 1 if any ERROR. No browser found: WARN and exit 0, unless the CI
env var is set, in which case exit 1 (CI must not skip silently).
Each rule has a must-fail fixture in tests/test_check_svg.py.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

CHROME_ENV = "CHROME_BIN"
CHROME_PATH_NAMES = ["google-chrome", "chromium", "chrome", "msedge"]
WINDOWS_BROWSER_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]
TIMEOUT_SECONDS = 30


@dataclass(frozen=True)
class Finding:
    level: str  # ERROR | WARN
    path: str
    message: str

    def __str__(self) -> str:
        return f"{self.level} {self.path}: {self.message}"


def find_browser() -> str | None:
    """CHROME_BIN env var, then PATH names, then the usual Windows install paths."""
    env = os.environ.get(CHROME_ENV)
    if env and Path(env).exists():
        return env
    for name in CHROME_PATH_NAMES:
        found = shutil.which(name)
        if found:
            return found
    for candidate in WINDOWS_BROWSER_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


# The page: inlines the SVG verbatim, forces the bundled Liberation Sans everywhere (an author
# stylesheet rule beats the SVG's own font-family presentation attribute even
# without !important, but we add it to be unambiguous), and a script measures
# the rendered geometry and writes the result as base64 JSON into a hidden
# div (base64 so non-ASCII diagram text can never be mis-escaped by HTML
# serialization when read back with --dump-dom).
PAGE_TEMPLATE = """<!doctype html>
<html><head><meta charset="utf-8">
<style>
  html, body { margin: 0; padding: 0; background: #fff; }
  @font-face { font-family: KitMeasureSans; font-weight: 400; src: url(data:font/ttf;base64,__FONT_REGULAR__); }
  @font-face { font-family: KitMeasureSans; font-weight: 700; src: url(data:font/ttf;base64,__FONT_BOLD__); }
  * { font-family: KitMeasureSans !important; }
</style>
</head>
<body>
__SVG_MARKUP__
<div id="result" style="display:none"></div>
<script>
Promise.all([document.fonts.load('13px KitMeasureSans'), document.fonts.load('bold 13px KitMeasureSans')]).then(function () { return document.fonts.ready; }).then(function () {
  function b64(str) {
    return btoa(unescape(encodeURIComponent(str)));
  }
  function applyMatrix(m, x, y) {
    return { x: m.a * x + m.c * y + m.e, y: m.b * x + m.d * y + m.f };
  }
  function globalBox(el) {
    var bb = el.getBBox();
    var ctm = el.getCTM();
    if (!ctm) return null;
    var pts = [
      applyMatrix(ctm, bb.x, bb.y),
      applyMatrix(ctm, bb.x + bb.width, bb.y),
      applyMatrix(ctm, bb.x, bb.y + bb.height),
      applyMatrix(ctm, bb.x + bb.width, bb.y + bb.height)
    ];
    var xs = pts.map(function (p) { return p.x; });
    var ys = pts.map(function (p) { return p.y; });
    return { minX: Math.min.apply(null, xs), maxX: Math.max.apply(null, xs),
             minY: Math.min.apply(null, ys), maxY: Math.max.apply(null, ys) };
  }
  function isInert(el) {
    return !!(el.closest && (el.closest('defs') || el.closest('marker') || el.closest('symbol')));
  }
  // SVG 'opacity' is not an inherited property: a parent <g opacity=".4">
  // composites its whole subtree at 40% visually, but a child's own
  // computed opacity stays 1. Walk ancestors ourselves to get the opacity a
  // reader actually sees. 'stroke-opacity' IS inherited, so getComputedStyle
  // already resolves it.
  function effectiveOpacity(el) {
    var o = parseFloat(getComputedStyle(el).strokeOpacity || '1');
    var node = el;
    while (node && node.nodeType === 1) {
      var op = parseFloat(getComputedStyle(node).opacity);
      if (!isNaN(op)) o *= op;
      if (node.tagName && node.tagName.toLowerCase() === 'svg') break;
      node = node.parentElement;
    }
    return o;
  }
  function describe(el) {
    var tag = el.tagName.toLowerCase();
    if (tag === 'rect') {
      return 'rect x=' + el.getAttribute('x') + ' y=' + el.getAttribute('y') +
             ' width=' + el.getAttribute('width') + ' height=' + el.getAttribute('height');
    }
    if (tag === 'line') {
      return 'line x1=' + el.getAttribute('x1') + ' y1=' + el.getAttribute('y1') +
             ' x2=' + el.getAttribute('x2') + ' y2=' + el.getAttribute('y2');
    }
    return 'path d="' + el.getAttribute('d') + '"';
  }

  var result = { ok: true, findings: [] };
  try {
    var svg = document.querySelector('svg');
    var TOL = 1; // px, per the brief
    var vb = svg.viewBox && svg.viewBox.baseVal && svg.viewBox.baseVal.width ? svg.viewBox.baseVal : null;
    var canvas = vb
      ? { minX: vb.x, minY: vb.y, maxX: vb.x + vb.width, maxY: vb.y + vb.height }
      : { minX: 0, minY: 0, maxX: svg.width.baseVal.value, maxY: svg.height.baseVal.value };

    var texts = [];
    Array.prototype.forEach.call(svg.querySelectorAll('text'), function (el) {
      if (isInert(el)) return;
      var content = el.textContent.trim();
      if (!content) return;
      var ax = parseFloat(el.getAttribute('x'));
      var ay = parseFloat(el.getAttribute('y'));
      var ctm = el.getCTM();
      if (!ctm) return;
      var anchor = applyMatrix(ctm, isNaN(ax) ? 0 : ax, isNaN(ay) ? 0 : ay);
      var box = globalBox(el);
      if (!box) return;
      texts.push({ el: el, content: content, anchor: anchor, box: box });
    });

    var rects = [];
    Array.prototype.forEach.call(svg.querySelectorAll('rect'), function (el) {
      if (isInert(el)) return;
      var box = globalBox(el);
      if (!box) return;
      // The full-canvas background rect is not a container any text is meant
      // to fit inside; checking the canvas bound directly already covers it.
      var isBackground = box.minX <= canvas.minX + 2 && box.minY <= canvas.minY + 2 &&
                          box.maxX >= canvas.maxX - 2 && box.maxY >= canvas.maxY - 2;
      rects.push({ el: el, box: box, area: (box.maxX - box.minX) * (box.maxY - box.minY), isBackground: isBackground });
    });

    // Rule (a): a text overflows the smallest rect containing its anchor
    // point, or the canvas. Picking by smallest area already prefers a small
    // label box over a big panel/frame rect that merely happens to also
    // contain the point, so panels need no separate exclusion.
    texts.forEach(function (t) {
      var candidates = rects.filter(function (r) {
        return !r.isBackground &&
          t.anchor.x >= r.box.minX && t.anchor.x <= r.box.maxX &&
          t.anchor.y >= r.box.minY && t.anchor.y <= r.box.maxY;
      });
      var container = null;
      candidates.forEach(function (r) {
        if (!container || r.area < container.area) container = r;
      });
      var checks = [{ box: canvas, label: 'the canvas (' + (canvas.maxX - canvas.minX) + 'x' + (canvas.maxY - canvas.minY) + ')' }];
      if (container) checks.push({ box: container.box, label: 'its container ' + describe(container.el) });
      checks.forEach(function (c) {
        if (t.box.minX < c.box.minX - TOL || t.box.maxX > c.box.maxX + TOL ||
            t.box.minY < c.box.minY - TOL || t.box.maxY > c.box.maxY + TOL) {
          result.findings.push({
            rule: 'a',
            message: "text '" + t.content + "' overflows " + c.label + " in Arial metrics"
          });
        }
      });
    });

    // Rule (b): a stroked line/path/rect-border crosses a text's bbox. A
    // rect's drawn border is as much "ink" as a line or path, so it is
    // sampled the same way. Strokes under 0.5 opacity are deliberately faint
    // guide/divider lines meant to run under text without being read as a
    // crossing, so they are excluded (both this file's dividers use .25/.4;
    // every meaningful arrow and border is opacity 1).
    var geoms = [];
    Array.prototype.forEach.call(svg.querySelectorAll('line, path, rect'), function (el) {
      if (isInert(el)) return;
      var stroke = getComputedStyle(el).stroke;
      if (!stroke || stroke === 'none') return;
      if (effectiveOpacity(el) < 0.5) return;
      geoms.push(el);
    });
    geoms.forEach(function (el) {
      var len;
      try { len = el.getTotalLength(); } catch (e) { return; }
      if (!len || isNaN(len)) return;
      var ctm = el.getCTM();
      if (!ctm) return;
      var strokeWidth = parseFloat(getComputedStyle(el).strokeWidth) || 1;
      var pad = strokeWidth / 2 + 1;
      var steps = Math.min(500, Math.max(20, Math.ceil(len / 2)));
      texts.forEach(function (t) {
        if (t.el === el) return;
        for (var i = 0; i <= steps; i++) {
          var p = el.getPointAtLength((i / steps) * len);
          var g = applyMatrix(ctm, p.x, p.y);
          if (g.x >= t.box.minX - pad && g.x <= t.box.maxX + pad &&
              g.y >= t.box.minY - pad && g.y <= t.box.maxY + pad) {
            result.findings.push({
              rule: 'b',
              message: "text '" + t.content + "' is crossed by a stroked " + describe(el) + " in Arial metrics"
            });
            break;
          }
        }
      });
    });

    // Rule (c): two text bboxes overlap.
    for (var i = 0; i < texts.length; i++) {
      for (var j = i + 1; j < texts.length; j++) {
        var a = texts[i].box, b = texts[j].box;
        var separate = a.maxX <= b.minX + TOL || b.maxX <= a.minX + TOL ||
                        a.maxY <= b.minY + TOL || b.maxY <= a.minY + TOL;
        if (!separate) {
          result.findings.push({
            rule: 'c',
            message: "text '" + texts[i].content + "' overlaps text '" + texts[j].content + "' in Arial metrics"
          });
        }
      }
    }
  } catch (err) {
    result = { ok: false, error: String((err && err.stack) || err) };
  }

  if (!document.fonts.check('13px KitMeasureSans') || !document.fonts.check('bold 13px KitMeasureSans')) {
    result = { ok: false, error: 'bundled measuring font did not load' };
  }
  document.getElementById('result').textContent = b64(JSON.stringify(result));
});
</script>
</body></html>
"""

RESULT_RE = re.compile(r'<div id="result"[^>]*>([^<]*)</div>')
SVG_RE = re.compile(r"<svg[\s\S]*</svg>")


def extract_svg_markup(svg_text: str) -> str:
    match = SVG_RE.search(svg_text)
    return match.group(0) if match else svg_text


FONT_DIR = Path(__file__).resolve().parent / "fonts"


def _font_b64(name: str) -> str:
    return base64.b64encode((FONT_DIR / name).read_bytes()).decode("ascii")


def render(svg_text: str, chrome_path: str) -> dict:
    html = (
        PAGE_TEMPLATE.replace("__FONT_REGULAR__", _font_b64("LiberationSans-Regular.ttf"))
        .replace("__FONT_BOLD__", _font_b64("LiberationSans-Bold.ttf"))
        .replace("__SVG_MARKUP__", extract_svg_markup(svg_text))
    )
    with tempfile.TemporaryDirectory() as tmp_dir:
        html_path = Path(tmp_dir) / "page.html"
        html_path.write_text(html, encoding="utf-8")
        url = html_path.resolve().as_uri()
        try:
            proc = subprocess.run(
                [
                    chrome_path, "--headless=new", "--disable-gpu", "--no-sandbox",
                    "--disable-dev-shm-usage", "--virtual-time-budget=5000",
                    "--dump-dom", url,
                ],
                capture_output=True, timeout=TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"ok": False, "error": f"could not run browser: {exc}"}
        # Binary capture + manual utf-8 decode: text=True would pick the
        # platform's default locale encoding (cp1252 on plain Windows
        # consoles), which can choke on the non-ASCII diagram text Chrome
        # dumps elsewhere in the DOM even though our own payload is base64.
        stdout = proc.stdout.decode("utf-8", errors="replace")
        match = RESULT_RE.search(stdout)
        if not match:
            stderr = proc.stderr.decode("utf-8", errors="replace")
            return {"ok": False, "error": f"no result payload (rc={proc.returncode}): {stderr[-500:]}"}
        try:
            payload = base64.b64decode(match.group(1)).decode("utf-8")
            return json.loads(payload)
        except (ValueError, json.JSONDecodeError) as exc:
            return {"ok": False, "error": f"could not decode payload: {exc}"}


def analyze(svg_text: str, path: str, chrome_path: str) -> list[Finding]:
    data = render(svg_text, chrome_path)
    if not data.get("ok", False):
        return [Finding("ERROR", path, f"could not render for layout check: {data.get('error', 'unknown error')}")]
    return [Finding("ERROR", path, f.get("message", "")) for f in data.get("findings", [])]


def check(root: Path) -> tuple[list[Finding], bool]:
    """Returns (findings, browser_found)."""
    docs_dir = root / "docs"
    svg_files = sorted(docs_dir.rglob("*.svg")) if docs_dir.exists() else []
    chrome = find_browser()
    if chrome is None:
        return [Finding("WARN", "docs", f"no Chrome/Edge found (set {CHROME_ENV}); SVG layout check skipped")], False
    findings: list[Finding] = []
    for path in svg_files:
        rel = path.relative_to(root).as_posix()
        findings += analyze(path.read_text(encoding="utf-8"), rel, chrome)
    return findings, True


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1]
    findings, browser_found = check(root)
    for finding in findings:
        print(finding)
    errors = sum(f.level == "ERROR" for f in findings)
    warns = sum(f.level == "WARN" for f in findings)
    print(f"check_svg: {errors} ERROR, {warns} WARN")
    if not browser_found:
        return 1 if os.environ.get("CI") else 0
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
