"""Check Git candidates and nested public archives without printing matched secrets."""
import argparse
from collections import Counter
import gzip
import io
import json
from pathlib import Path
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    'account-sid': re.compile(r'(?i)S-1-5-21-(?:\d+-){3}\d+'),
    'device-or-session': re.compile(r'GPU-[0-9a-fA-F-]{36}|local-[a-f0-9]{64}|calendar-[a-f0-9]{12}\b'),
    'gateway-owner': re.compile(r'gateway_input_owner.{1,24}[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}'),
    'private-key': re.compile(r'-----BEGIN (?:OPENSSH |RSA |EC )?PRIVATE KEY-----'),
    'access-token': re.compile(r'gh[pousr]_[A-Za-z0-9]{25,}|github_pat_[A-Za-z0-9_]{30,}|sk-[A-Za-z0-9_-]{25,}'),
    'credential-url': re.compile(r'https?://[^\s/:@]+:[^\s/@]+@'),
    'personal-path': re.compile(r'(?i)[a-z]:[\\/]+(?:Users|GitHub|Program Files|Models)[\\/]+|/(?:home|Users)/[a-z_][\w.-]*/'),
}
PRIVATE_PARTS = {'.local', '.cache', '.venv', '.idea', '.git', 'credentials', 'secrets', '__pycache__'}
BINARY = {'.png', '.pdf', '.jpg', '.jpeg', '.ico'}
PRIVATE_REVIEW_FIELDS = {'reviewer_1_strict', 'reviewer_2_strict', 'reviewer_dispositions'}


def candidates():
    output = subprocess.check_output(['git', 'ls-files', '-c', '-o', '--exclude-standard', '-z'], cwd=ROOT)
    return sorted({name for name in output.decode('utf-8').split('\0') if name and (ROOT/name).is_file()})


def scan_bytes(name, data, findings):
    path = Path(name.split('!')[-1])
    if '!' in name and PRIVATE_PARTS.intersection(path.parts):
        findings.append({'file': name, 'rule': 'private-file-in-archive'})
    if path.suffix == '.zip':
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for entry in archive.infolist():
                if not entry.is_dir():
                    scan_bytes(name+'!'+entry.filename, archive.read(entry), findings)
        return
    if path.suffix == '.gz':
        scan_bytes(name.removesuffix('.gz'), gzip.decompress(data), findings)
        return
    if path.suffix.lower() in BINARY:
        return
    text = data.decode('utf-8', errors='replace')
    if path.suffix == '.json':
        try:
            value = json.loads(text.lstrip('\ufeff'))
        except ValueError:
            value = None
        def contains_review_records(item):
            if isinstance(item, dict):
                return bool(PRIVATE_REVIEW_FIELDS.intersection(item)) or any(contains_review_records(v) for v in item.values())
            return isinstance(item, list) and any(contains_review_records(v) for v in item)
        if contains_review_records(value):
            findings.append({'file': name, 'rule': 'individual-review-records'})
    for kind, pattern in PATTERNS.items():
        if pattern.search(text) or pattern.search(name):
            findings.append({'file': name, 'rule': kind})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--staged', action='store_true', help='Read actual Git index blobs instead of working files')
    args = parser.parse_args()
    findings = []
    files = (subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode('utf-8').rstrip('\0').split('\0')
             if args.staged else candidates())
    for name in files:
        path = ROOT/name
        if PRIVATE_PARTS.intersection(Path(name).parts) or Path(name).name.startswith('.env') and Path(name).name != '.env.example':
            findings.append({'file': name, 'rule': 'private-file-in-git'})
        data = subprocess.check_output(['git', 'show', ':'+name], cwd=ROOT) if args.staged else path.read_bytes()
        if len(data) >= 100*1024*1024:
            findings.append({'file': name, 'rule': 'github-file-size-limit'})
        scan_bytes(name, data, findings)
    result = {'candidate_files': len(files), 'findings': findings,
              'finding_counts': dict(Counter(item['rule'] for item in findings)),
              'staged': args.staged,
              'scope': 'Git files and archive contents; not a guarantee of absence of every kind of sensitive information.'}
    if args.output:
        if not args.output.resolve().is_relative_to((ROOT/'.local').resolve()):
            raise ValueError('Store this machine-specific audit under ignored .local')
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(result, indent=2))
    raise SystemExit(bool(findings))


if __name__ == '__main__':
    main()
