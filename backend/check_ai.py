"""Asks the real AI about scan names with known answers. Run it after changing the prompt or the model.

    docker compose exec backend python check_ai.py

It needs a Gemini key and takes about 4 minutes, because the free tier allows 15 requests a minute.
"""

import sys
import time

from ai import Suggestion, ask

BRAIN, ABDOMEN, SPINE, CHEST, ULTRASOUND = (
    "CT-BRAIN-PLAIN", "CT-ABD-PELVIS-CON", "MR-LSPINE-PLAIN", "XR-CHEST-PA", "US-ABDOMEN-WHOLE")
SECONDS_BETWEEN = 4.5

# The hospital's name, the type of scan, and the right answers. None means nothing on the list is the same scan.
REAL = [  # copied from the public price lists of AIIMS Bathinda, Nalbari and Diphu medical colleges
    ("NCCT Brain", "CT", [BRAIN]),
    ("CT Brain Plain", "CT", [BRAIN]),
    ("CECT Brain", "CT", [None]),
    ("CT Brain Contrast", "CT", [None]),
    ("CT Head Plain and Contrast", "CT", [None]),
    ("NCCT head with C spine", "CT", [None]),
    ("CT Angiography Brain", "CT", [None]),
    ("CECT Abdomen", "CT", [None]),
    ("Whole Abdomen with contrast", "CT", [ABDOMEN, None]),  # it usually includes the pelvis, but does not say so
    ("C.T. Scan Whole Abdomen Plain (OPD)", "CT", [None]),
    ("C.T. Scan Whole Abdomen Plain & Contrast (OPD)", "CT", [None]),
    ("C.T. Scan Lower Abdomen/Pelvis Plain & Contrast (IN.)", "CT", [None]),
    ("MRI LS Spine", "MR", [SPINE]),
    ("MRI Lumbosacral spine", "MR", [SPINE]),
    ("MRI Lumbosacral spine with screening of whole spine", "MR", [None]),
    ("MRI DL SPine", "MR", [None]),
    ("MRI Knee", "MR", [None]),
    ("X Ray Chest 1 View", "DX", [CHEST]),
    ("X Ray Chest 2 View", "DX", [None]),
    ("X Ray LS Spine", "DX", [None]),
    ("USG whole Abdomen", "US", [ULTRASOUND]),
    ("Ultrasound Abdomen", "US", [ULTRASOUND, None]),  # it does not say the whole abdomen
    ("Ultrasound Pelvis", "US", [None]),
    ("USG-KUB/Prostate/Scrotal", "US", [None]),
]
TRICKY = [  # made up. Most are close to a scan on the list, and some were answered wrongly before
    ("USG Whole Abd", "US", [ULTRASOUND]),
    ("USG Whole Abd", "CT", [None]),
    ("NCCT Abdomen Pelvis", "CT", [None]),
    ("CT Abdomen Pelvis", "CT", [None]),
    ("CECT Abd + Pelvis", "CT", [ABDOMEN]),
    ("CT Abdomen & Pelvis with IV contrast", "CT", [ABDOMEN]),
    ("CT Head", "CT", [BRAIN]),
    ("MRI LS Spine with Contrast", "MR", [None]),
    ("MRI LS Spine P+C", "MR", [None]),
    ("XR Chest PA", "DX", [CHEST]),
    ("CXR", "CR", [CHEST]),
    ("Digital X-Ray Chest AP Supine", "DX", [None]),
    ("X-Ray Chest Lateral", "DX", [None]),
    ("Chest PA and Lateral", "DX", [None]),
    ("Mammography Both Breasts", "MG", [None]),
]


def ask_patiently(name: str, modality: str) -> Suggestion:
    """Google is sometimes busy or asks us to slow down. Wait and try again before giving up."""
    for wait in (20, 40, 60):
        try:
            return ask("TEST", name, modality)
        except Exception as error:
            print(f"(waiting {wait} s: {error})", flush=True)
            time.sleep(wait)
    return ask("TEST", name, modality)


def main() -> None:
    wrong = 0
    names = REAL + TRICKY
    for name, modality, right in names:
        try:
            suggestion = ask_patiently(name, modality)
        except Exception as error:
            sys.exit(f"Stopped at {name!r}. The AI did not answer: {error!r}")
        ok = suggestion.code in right
        wrong += not ok
        print(f"{'ok   ' if ok else 'WRONG'} {name} ({modality}): {suggestion.code or 'nothing fits'}. {suggestion.reason}", flush=True)
        time.sleep(SECONDS_BETWEEN)
    print(f"{len(names) - wrong} of {len(names)} right")
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
