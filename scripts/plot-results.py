#!/usr/bin/env python3
"""Regenerate figures from the six actual successful measurements only."""
import argparse, csv, json, math, statistics
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('csv',type=Path)
p.add_argument('--accelerator',choices=['tcg','kvm'])
p.add_argument('--vcpus',type=int)
p.add_argument('--output-dir',type=Path)
a=p.parse_args()
sidecar=a.csv.parent/'experiment.json'
experiment=json.loads(sidecar.read_text()) if sidecar.exists() else {}
a.accelerator=a.accelerator or experiment.get('accelerator','tcg')
a.vcpus=a.vcpus or experiment.get('vcpus',4)
assert a.accelerator in ['tcg','kvm'] and a.vcpus>0
with a.csv.open() as f: rows=list(csv.DictReader(f))
assert len(rows)==6, 'Exactly six measured runs required'
groups={v:[] for v in ['cfs','nest']}
for v in groups:
 rs=[r for r in rows if r['variant']==v]
 assert len(rs)==3 and {r['run'] for r in rs}=={'1','2','3'}, 'Three unique runs per kernel required'
 for r in sorted(rs,key=lambda r:int(r['run'])):
  assert r['exit_status']=='0' and r['workload']=='gcc-9.3.0-configure'
  t=float(r['elapsed_seconds']);assert math.isfinite(t) and t>0;groups[v].append(t)
med={v:statistics.median(ts) for v,ts in groups.items()}
speedup=med['cfs']/med['nest']
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
root=Path(__file__).resolve().parents[1];out=a.output_dir or root/'figures';out.mkdir(parents=True,exist_ok=True)
plot_title=f'GCC 9.3.0 configure · QEMU {a.accelerator.upper()} · {a.vcpus} vCPUs'
plt.rcParams.update({'font.family':'DejaVu Sans','font.size':12,'axes.spines.top':False,'axes.spines.right':False})
fig,ax=plt.subplots(figsize=(7,5)); fig.subplots_adjust(bottom=.25,top=.88,left=.17,right=.97)
for x,(v,color,marker) in enumerate([('cfs','#35639B','o'),('nest','#B87923','s')]):
 ts=groups[v];ax.scatter([x-.08,x,x+.08],ts,c=color,marker=marker,s=65,zorder=3)
 ax.hlines(med[v],x-.22,x+.22,color=color,lw=2.5)
 ax.annotate(f'median {med[v]:.3f} s',(x,med[v]),xytext=(12,10),textcoords='offset points')
ax.set(xticks=[0,1],xticklabels=['CFS / Linux 5.9','Original Nest / Linux 5.9'],ylabel='Elapsed configure time (seconds)',title=plot_title)
ax.set_ylim(bottom=0);ax.grid(axis='y',alpha=.2)
fig.text(.5,.005,f'3 measured runs per kernel; median speedup = {speedup:.3f}×.\nOne workload under QEMU; no physical-core frequency or energy claim.',ha='center',fontsize=10)
fig.savefig(out/'timings.png',dpi=180,bbox_inches='tight');fig.savefig(out/'timings.pdf',bbox_inches='tight');plt.close(fig)
fig,ax=plt.subplots(figsize=(7,5)); fig.subplots_adjust(bottom=.25,top=.88,left=.17,right=.97)
for x,(v,color,marker) in enumerate([('cfs','#35639B','o'),('nest','#B87923','s')]):
 vals=[100*(med['cfs']/t-1) for t in groups[v]]
 center=100*(med['cfs']/med[v]-1)
 ax.scatter([x-.08,x,x+.08],vals,c=color,marker=marker,s=65,zorder=3)
 ax.hlines(center,x-.22,x+.22,color=color,lw=2.5)
 ax.annotate(f'{center:+.1f}%',(x,center),xytext=(12,10),textcoords='offset points')
ax.axhline(0,color='#444444',lw=1,ls=':')
ax.set(xticks=[0,1],xticklabels=['CFS / Linux 5.9','Original Nest / Linux 5.9'],ylabel='Speedup relative to median CFS time (%)',title=plot_title)
ax.grid(axis='y',alpha=.2)
fig.text(.5,.005,'Points: 100 × (median CFS seconds / run seconds − 1). Lines: medians.\n3 runs per kernel; observation spread is not a confidence interval.',ha='center',fontsize=10)
fig.savefig(out/'speedup.png',dpi=180,bbox_inches='tight');fig.savefig(out/'speedup.pdf',bbox_inches='tight');plt.close(fig)
# Keep the original panel intact and visibly distinguish its machines and summary.
fig,(left,right)=plt.subplots(1,2,figsize=(16,7),gridspec_kw={'width_ratios':[1.5,1]},layout='constrained')
left.imshow(plt.imread(root/'figures'/'paper-figure-5.png'));left.axis('off');left.set_title('Original paper · Figure 5 (crop)\nLawall et al., EuroSys 2022',fontsize=14)
right.imshow(plt.imread(out/'speedup.png'));right.axis('off');right.set_title(f'Our partial reproduction · QEMU {a.accelerator.upper()}',fontsize=14)
fig.savefig(out/'comparison.png',dpi=180,bbox_inches='tight');fig.savefig(out/'comparison.pdf',bbox_inches='tight');plt.close(fig)
summary={'raw_seconds':groups,'median_seconds':med,'median_speedup_cfs_over_nest':speedup,'speedup_percent':100*(speedup-1),'n_per_kernel':3,'source_csv':str(a.csv),'accelerator':a.accelerator,'vcpus':a.vcpus}
(out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n');print(json.dumps(summary,indent=2))
