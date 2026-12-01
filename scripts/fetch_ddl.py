"""Download the Development Data Lab eCourts dataset and unpack the CSV parts we use.

Source: https://www.devdatalab.org/judicial-data  (CC BY-NC-SA 4.0, non-commercial use only)
Result in data/raw/: keys/*.csv, acts_sections.csv, judges_clean.csv, cases_cases.tar.gz
"""
import subprocess
import tarfile
import zipfile
from pathlib import Path

URL = "https://www.dropbox.com/sh/hkcde3z2l1h9mq1/AADRe-BuBQ92ozAJiG7YERdCa?dl=1"
ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
ZIP = ROOT / "data" / "ddl_full.zip"
RAW.mkdir(parents=True, exist_ok=True)

if not ZIP.exists():
    print("downloading ~5 GB …")
    subprocess.run(["curl", "-L", "--retry", "4", "-o", str(ZIP), URL], check=True)

with zipfile.ZipFile(ZIP) as z:
    for name, dest in [("csv/keys/keys.tar.gz", "keys_keys.tar.gz"),
                       ("csv/cases/cases.tar.gz", "cases_cases.tar.gz"),
                       ("csv/judges_clean.tar.gz", "judges_clean.tar.gz"),
                       ("csv/acts_sections.tar.gz", "acts_sections.tar.gz")]:
        print("extracting", name)
        with z.open(name) as src, open(RAW / dest, "wb") as out:
            while chunk := src.read(1 << 24):
                out.write(chunk)

(RAW / "keys").mkdir(exist_ok=True)
for tgz, target in [("keys_keys.tar.gz", RAW / "keys"), ("judges_clean.tar.gz", RAW), ("acts_sections.tar.gz", RAW)]:
    with tarfile.open(RAW / tgz) as t:
        t.extractall(target, filter="data")
    if tgz != "keys_keys.tar.gz":
        (RAW / tgz).unlink()
print("done — cases stay compressed in cases_cases.tar.gz (streamed by build_dataset.py)")
