#!/usr/bin/env python3
"""Fetch bounded research branch snapshots for read-only discovery in Actions."""
import json
from pathlib import Path
import subprocess
import sys

def run(*args):
    return subprocess.run(["git",*args],capture_output=True,text=True)

out=Path(sys.argv[1])
listing=run("ls-remote","--heads","origin","refs/heads/research/*")
if listing.returncode:
    raise SystemExit(listing.stderr)
heads=sorted(set(line.split()[0] for line in listing.stdout.splitlines() if line.strip()))
limit=100
selected=heads[:limit]
fetched=[]
failed=[]
history=run("fetch","--no-tags","--deepen=300","origin","main")
for i in range(0,len(selected),10):
    batch=selected[i:i+10]
    result=run("fetch","--no-tags","--depth=1","origin",*batch)
    for sha in batch:
        if run("cat-file","-e",sha+"^{commit}").returncode==0:
            fetched.append(sha)
        else:
            failed.append(sha)
out.parent.mkdir(parents=True,exist_ok=True)
out.write_text(json.dumps({"discoveredHeadCount":len(heads),"headLimit":limit,
    "headLimitReached":len(heads)>limit,"fetched":fetched,"failed":failed,
    "historyFetchFailed":history.returncode!=0},indent=2)+"\n")
