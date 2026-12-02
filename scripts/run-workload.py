#!/usr/bin/env python3
"""Run only the artifact's GCC configure command; preparation is outside timing."""
import argparse, csv, hashlib, json, os, shutil, subprocess, time, uuid
from pathlib import Path
p=argparse.ArgumentParser(); p.add_argument('variant',choices=['cfs','nest']); p.add_argument('--phase',choices=['feasibility','measure'],default='feasibility'); p.add_argument('--cpu-list',default='0-3'); a=p.parse_args()
root=Path.home()/'nest'; inputs=root/'inputs'; results=root/'results'; results.mkdir(exist_ok=True)
release=os.uname().release
assert ('-cfs-qemu' if a.variant=='cfs' else '-nest-qemu') in release, release
possible=Path('/sys/devices/system/cpu/possible').read_text().strip(); assert possible==a.cpu_list, possible
archive=inputs/'gcc-prepared.tar'
assert archive.exists(), 'Run prepare-workload.sh first'
command=['taskset','-c',possible,'./configure','--disable-multilib','--enable-checking=release']
topology=subprocess.check_output(['lscpu','-p=CPU,CORE,SOCKET,NODE'],universal_newlines=True)
memory_bytes=os.sysconf('SC_PAGE_SIZE')*os.sysconf('SC_PHYS_PAGES')
if a.cpu_list=='0-63':
 entries=[line.split(',') for line in topology.splitlines() if line and not line.startswith('#')]
 assert len(entries)==64 and {e[2] for e in entries}=={'0','1'} and {e[3] for e in entries}=={'0','1'}, 'Expected two sockets and two NUMA nodes'
 core_pairs={(e[2],e[1]) for e in entries}
 assert len(core_pairs)==32 and all(sum((e[2],e[1])==c for e in entries)==2 for c in core_pairs), 'Expected 16 cores/socket and two threads/core'
 assert all(sum(e[2]==s for e in entries)==32 for s in ['0','1']), 'Expected 32 logical CPUs/socket'
 assert 188*2**30 < memory_bytes <=192*2**30, 'Expected 192 GiB RAM, less kernel reservations'
metadata={'topology':topology,'kernel':release,'variant':a.variant,'phase':a.phase,'command':command,'cpu_possible':possible,'memory_bytes':memory_bytes,'prepared_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'time_utc':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())}
(results/f'{a.variant}-{a.phase}-environment.json').write_text(json.dumps(metadata,indent=2))
csvpath=results/'measurements.csv'
attempts=results/'attempts.jsonl'
prior=[json.loads(line) for line in attempts.read_text().splitlines()] if attempts.exists() else []
completed=set()
if a.phase=='measure':
 for v in ['cfs','nest']:
  env=json.loads((results/f'{v}-feasibility-environment.json').read_text())
  assert env['topology']==topology and env['prepared_sha256']==metadata['prepared_sha256'], 'Feasibility environment mismatch'
 assert all(any(r['variant']==v and r['run']=='feasibility' and r['valid'] for r in prior) for v in ['cfs','nest']), 'Both kernel feasibility runs must pass first'
 assert 'ACTIVATION_CHECK_PASSED' in (root/'evidence'/f'activation-{a.variant}.txt').read_text(), 'Run activation verification first'
 if csvpath.exists():
  with csvpath.open() as f: rows=[r for r in csv.DictReader(f) if r['variant']==a.variant]
  assert len({r['run'] for r in rows})==len(rows), 'Duplicate measurements'
  assert all(r['exit_status']=='0' for r in rows), 'Invalid CSV status'
  completed={r['run'] for r in rows}
 warmup_done=any(r['variant']==a.variant and r['run']=='warmup' and r['valid'] for r in prior)
 runs=([] if warmup_done else ['warmup'])+[r for r in ['1','2','3'] if r not in completed]
else: runs=['feasibility']
for run in runs:
 work=root/'work'; shutil.rmtree(work,ignore_errors=True); work.mkdir()
 subprocess.run(['tar', '-xf', archive, '-C', work], check=True)
 source=work/'gcc-9.3.0'
 assert not (source/'config.status').exists() and not (source/'Makefile').exists()
 log=results/f'{a.variant}-{run}-{uuid.uuid4().hex[:8]}.log'
 with log.open('wb') as f:
  start=time.perf_counter() if run != 'warmup' else None
  proc=subprocess.run(command,cwd=source,stdout=f,stderr=subprocess.STDOUT)
  elapsed=time.perf_counter()-start if start is not None else None
 valid=proc.returncode==0 and (source/'config.status').is_file() and (source/'Makefile').is_file()
 observation={'variant':a.variant,'workload':'gcc-9.3.0-configure','run':run,'elapsed_seconds':elapsed,'exit_status':proc.returncode,'valid':valid,'log':log.name}
 with (results/'attempts.jsonl').open('a') as f: f.write(json.dumps(observation)+'\n')
 print(json.dumps(observation),flush=True)
 if not valid: raise SystemExit('Configure failed or expected output missing; inspect '+str(log))
 if run in ['1','2','3']:
  new=not csvpath.exists()
  with csvpath.open('a',newline='') as f:
   writer=csv.DictWriter(f,fieldnames=['variant','workload','run','elapsed_seconds','exit_status'])
   if new: writer.writeheader()
   writer.writerow({k:observation[k] for k in writer.fieldnames})
