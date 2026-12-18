"""OMR aniqligini ground-truth dataset bilan o'lchash.

Dataset: papka ichida rasmlar + ground_truth.json:
  {"img001.jpg": {"student_id": "1234", "test_id": "0042", "n_questions": 90, "answers": ["A","C",null,...(90 yoki 60 ta)]}, ...}
  answers: "A".."D" yoki null (haqiqatan bo'sh), "MULTI" (ikki belgi), "UNREADABLE" (inson ham ajrata olmaydi)

Ishga tushirish:  python -m scripts.evaluate_omr dataset_dir [--max-wrong-rate 0.0005]
Ko'rsatkichlar: aniqlik, FALSE POSITIVE (noto'g'ri harf qabul qilindi), FALSE NEGATIVE (bor belgi BLANK deb olindi),
noaniq (review'ga tushgan) ulushi, ID aniqligi, rad etilgan rasmlar.
"""
import argparse
import json
import sys
from pathlib import Path

import cv2

from omr.config import OMRConfig
from omr.pipeline import scan_image
from omr.template import default_template


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--max-wrong-rate", type=float, default=0.0005)
    a = ap.parse_args()
    root = Path(a.dataset)
    gt = json.loads((root / "ground_truth.json").read_text(encoding="utf-8"))
    tot = ok = fp = fn = unc = 0
    id_ok = id_tot = rejected = 0
    for name, truth in gt.items():
        img = cv2.imread(str(root / name))
        nq = truth.get("n_questions") or len(truth["answers"])      # 60 yoki 90
        out = scan_image(img, OMRConfig(), default_template(n_questions=nq))
        if not out.valid:
            rejected += 1
            print(f"{name}: REJECTED {out.invalid_reasons}")
            continue
        id_tot += 1
        id_ok += int(out.student_id.value == truth["student_id"])
        for i, t in enumerate(truth["answers"]):
            r = out.answers[i]
            if t == "UNREADABLE":
                continue
            tot += 1
            if t == "MULTI":
                ok += r.status == "MULTIPLE_MARK"
                fp += r.status == "ANSWERED"
                unc += r.status in ("UNCERTAIN",)
                continue
            if r.status in ("UNCERTAIN", "MULTIPLE_MARK"):
                unc += 1
            elif t is None:
                ok += r.status == "BLANK"
                fp += r.status == "ANSWERED"
            else:
                if r.status == "ANSWERED":
                    ok += r.answer == t
                    fp += r.answer != t
                else:
                    fn += 1
    print(f"\nRasmlar: {len(gt)}  rad etilgan: {rejected}  ID aniqligi: {id_ok}/{id_tot}")
    print(f"Doiralar: {tot}  to'g'ri: {ok} ({ok / max(tot, 1):.4%})  FALSE POSITIVE: {fp}  FALSE NEGATIVE: {fn}  noaniq(review): {unc} ({unc / max(tot, 1):.3%})")
    wrong_rate = fp / max(tot, 1)
    print(f"Noto'g'ri qabul qilish darajasi: {wrong_rate:.5%} (chegara {a.max_wrong_rate:.5%})")
    sys.exit(0 if wrong_rate <= a.max_wrong_rate and id_ok == id_tot else 1)


if __name__ == "__main__":
    main()
