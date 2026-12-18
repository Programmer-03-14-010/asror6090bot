"""SINTETIK regressiya dataseti (real suratlar o'rnini bosmaydi!):
python -m scripts.make_synthetic_dataset out_dir 40 [90|60]"""
import json
import sys
from pathlib import Path

import cv2
import numpy as np

from omr.synthetic import camera_shot, default_template, fill_sheet, random_answers, render_blank

out = Path(sys.argv[1] if len(sys.argv) > 1 else "synthetic_ds")
n = int(sys.argv[2]) if len(sys.argv) > 2 else 20
nq = int(sys.argv[3]) if len(sys.argv) > 3 else 90
tpl = default_template(n_questions=nq)
out.mkdir(parents=True, exist_ok=True)
blank = render_blank(tpl)
rng = np.random.default_rng(7)
gt = {}
for i in range(n):
    sid = f"{int(rng.integers(1, 9999)):04d}"
    ans = random_answers(nq, 1000 + i, 0.06)
    sheet = fill_sheet(blank, ans, sid, "0042", "", tpl=tpl, seed=i, ink=int(rng.integers(30, 100)))
    shot = camera_shot(sheet, seed=i, rot_deg=float(rng.uniform(-8, 8)), tilt=float(rng.uniform(-0.08, 0.08)),
                       blur=float(rng.choice([0, 0.8, 1.5])), noise=float(rng.uniform(2, 9)), shadow=float(rng.choice([0, 0.4])),
                       jpeg_q=int(rng.integers(55, 92)), frame=(int(rng.choice([1600, 2400, 3000])),) * 0 + (2400, 3200))
    name = f"s{i:03d}.jpg"
    cv2.imwrite(str(out / name), shot)
    gt[name] = {"student_id": sid, "test_id": "0042", "n_questions": nq, "answers": ans}
(out / "ground_truth.json").write_text(json.dumps(gt), encoding="utf-8")
print("tayyor:", out)
