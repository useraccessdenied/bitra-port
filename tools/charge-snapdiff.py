import sys,os,glob,re
d=sys.argv[1]
keys=sys.argv[2:]
prev={}
for f in sorted(glob.glob(os.path.join(d,'s*.txt'))):
    L=open(f,errors='replace').read().splitlines()
    hdr=L[0]
    cur={}
    for l in L[1:]:
        if l.startswith('/sys/class/power_supply/') and ': ' in l:
            k,v=l[len('/sys/class/power_supply/'):].split(': ',1)
            cur[k]=v
    ch=[]
    for k in keys:
        if cur.get(k)!=prev.get(k): ch.append(f"{k}={cur.get(k)}")
    if ch: print(hdr[3:], os.path.basename(f), ' | '.join(ch))
    prev=cur
