"""Bo'sh titul varag'i PDF + shablon JSON (60 va 90 talik):  python -m scripts.generate_template [chiqish_papkasi]"""
import sys
from pathlib import Path

from omr.sheet_pdf import build_sheet_pdf
from omr.template import default_template

out = Path(sys.argv[1] if len(sys.argv) > 1 else "exports")
out.mkdir(parents=True, exist_ok=True)
for n in (60, 90):
    tpl = default_template(n_questions=n)
    tpl.to_json(out / f"template_a4_{n}.json")
    print(build_sheet_pdf(out / f"titul_varagi_{n}.pdf", tpl))
