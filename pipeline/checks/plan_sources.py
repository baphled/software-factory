#!/usr/bin/env python3
"""plan_sources.py: every requirement of a plan names the review rows or owner words it came from.

  plan_sources.py --plan FILE [--ledger FILE]... [--jobs DIR] [--legacy SHA256]

FILE is a plan, `PLAN-<ID>-rN-label.md`. Its requirements table (first header cell `ID`, second naming what must hold or
the requirement) has a `Sources` column; each row's cell names at least one source:
- a ledger row id (`P-T-035`, `NEW-3`) found in a named ledger (a table whose header has a `destination` or `proposed home` column);
- an owner direction dated `owner YYYY-MM-DD` (`owner` followed by a digit must then be a real ISO date);
- a job folder, `job NAME` or `jobs/NAME`, that exists in DIR (default `jobs` of the folder holding `evidence/`).
Every ledger row whose destination names the plan's id is cited by some requirement. A plan whose table has no Sources
column is refused naming its header line, unless `--legacy` gives the sha256 of that very file (plans written before
this check).

Exits: 0 passes (one summary line), 1 a rule broken (one `line N:` per fault, `NAME line N:` for a ledger row), 2 a plan
or ledger that cannot be read. Writes nothing; standard library only.
"""
import argparse
import datetime
import hashlib
import os
import re
import sys

ROW_ID = re.compile(r'\b(?:P-[A-Z]+|NEW)-\d+\b')
OWNER = re.compile(r'\bowner\s+(\d[\w-]*)')
JOB = re.compile(r'\bjobs?[ /]([^\s;,)]+)')


def cells(line):
    return [c.strip() for c in line.strip().strip('|').split('|')] if line.lstrip().startswith('|') else None


def read_bytes(path):
    try:
        with open(path, 'rb') as handle:
            return handle.read()
    except OSError as err:
        return unreadable(path, err)


def split_lines(path, data):
    try:
        return data.decode('utf-8').splitlines()
    except UnicodeDecodeError as err:
        return unreadable(path, err)


def read_lines(path):
    return split_lines(path, read_bytes(path))


def unreadable(path, err):
    print(f'{path}: cannot be read: {err}', file=sys.stderr)
    sys.exit(2)


def read_ledger(path):
    """(id -> (line, destination)) of a ledger: the rows of the table whose header has a destination column."""
    rows, dest, seen = {}, None, False
    for number, line in enumerate(read_lines(path), 1):
        row = cells(line)
        if row is None:
            continue
        names = [c.lower() for c in row]
        home = [n for n in ('destination', 'proposed home') if n in names]
        if home:
            dest, seen = names.index(home[0]), True
        elif names[0] == 'id':
            dest = None  # another table: its rows have no destination column
        elif dest is not None and len(row) > dest and ROW_ID.fullmatch(row[0]):
            rows[row[0]] = (number, row[dest])
    if not seen:
        unreadable(path, 'no table with a destination column')
    return rows


def requirements(lines):
    """(header line number, index of Sources or None, [(line number, cells)]) of the requirements table, or None."""
    for number, line in enumerate(lines, 1):
        head = cells(line)
        if head and len(head) > 1 and head[0] == 'ID' and re.search(r'must hold|requirement', head[1], re.I):
            body = []
            for later, text in enumerate(lines[number + 1:], number + 2):  # skip the |---| rule
                row = cells(text)
                if row is None:
                    break
                body.append((later, row))
            source = [c.lower() for c in head].index('sources') if 'sources' in [c.lower() for c in head] else None
            return number, source, body
    return None


def check(plan, ledgers, jobs, legacy):
    data = read_bytes(plan)
    lines = split_lines(plan, data)
    table = requirements(lines)
    if table is None:
        return ['line 1: no requirements table (first header cell ID)']
    header, column, body = table
    if column is None:
        if legacy == hashlib.sha256(data).hexdigest():
            return []
        return [f'line {header}: no Sources column (a plan older than this check gives its sha256 to --legacy)']
    known = {}
    for ledger in ledgers:
        known.update(read_ledger(ledger))
    faults, cited = [], set()
    for number, row in body:
        text = row[column] if len(row) > column else ''
        good = 0
        for rid in ROW_ID.findall(text):
            if rid in known:
                good += 1
                cited.add(rid)
            else:
                faults.append(f'line {number}: row id {rid} is in no named ledger')
        for date in OWNER.findall(text):
            if valid_date(date):
                good += 1
            else:
                faults.append(f'line {number}: owner date {date} is not a YYYY-MM-DD date')
        for name in JOB.findall(text):
            if re.fullmatch(r'[\w.-]+', name) and name not in ('.', '..') and os.path.isdir(os.path.join(jobs, name)):
                good += 1
            else:
                faults.append(f'line {number}: job {name} is not a folder of the jobs folder')
        if not good:
            faults.append(f'line {number}: {row[0]} names no source')
    plan_id = re.match(r'PLAN-[A-Z]+-\d+', os.path.basename(plan))
    for ledger in ledgers:
        for rid, (number, dest) in read_ledger(ledger).items():
            if plan_id and re.search(re.escape(plan_id[0]) + r'(?!\d)', dest) and rid not in cited:
                faults.append(f'{os.path.basename(ledger)} line {number}: {rid} names {plan_id[0]} but no requirement cites it')
    return faults


def valid_date(text):
    try:
        return bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}', text)) and bool(datetime.date.fromisoformat(text))
    except ValueError:
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--plan', required=True)
    parser.add_argument('--ledger', action='append', default=[])
    parser.add_argument('--jobs')
    parser.add_argument('--legacy')
    args = parser.parse_args()
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(args.plan)))))
    faults = check(args.plan, args.ledger, args.jobs or os.path.join(root, 'jobs'), args.legacy)
    for fault in faults:
        print(fault)
    if not faults:
        print(f'plan sources ok: {os.path.basename(args.plan)}')
    return 1 if faults else 0


if __name__ == '__main__':
    sys.exit(main())
