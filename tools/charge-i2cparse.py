import sys,re,collections
# parse ftrace i2c events into transactions
pat=re.compile(r'^\s*(.+?)-(\d+)\s+\[(\d+)\]\s+\S+\s+([\d.]+): (i2c_write|i2c_read|i2c_reply|i2c_result): i2c-(\d+) (.*)$')
out=open(sys.argv[2],'w')
pend={}  # key (comm-pid, bus) -> current transfer
for line in open(sys.argv[1],errors='replace'):
    m=pat.match(line)
    if not m: continue
    comm,pid,cpu,ts,ev,bus,rest=m.groups()
    key=(pid,bus)
    if ev=='i2c_write':
        mm=re.match(r'#(\d+) a=([0-9a-f]+) f=([0-9a-f]+) l=(\d+) \[(.*)\]',rest)
        idx,a,f,l,data=mm.groups()
        if idx=='0': pend[key]={'t':ts,'comm':comm,'a':a,'msgs':[]}
        pend.setdefault(key,{'t':ts,'comm':comm,'a':a,'msgs':[]})['msgs'].append(('W',data))
    elif ev=='i2c_read':
        mm=re.match(r'#(\d+) a=([0-9a-f]+) f=([0-9a-f]+) l=(\d+)',rest)
        idx,a,f,l=mm.groups()
        if idx=='0': pend[key]={'t':ts,'comm':comm,'a':a,'msgs':[]}
    elif ev=='i2c_reply':
        mm=re.match(r'#(\d+) a=([0-9a-f]+) f=([0-9a-f]+) l=(\d+) \[(.*)\]',rest)
        idx,a,f,l,data=mm.groups()
        pend.setdefault(key,{'t':ts,'comm':comm,'a':a,'msgs':[]})['msgs'].append(('R',data))
    elif ev=='i2c_result':
        p=pend.pop(key,None)
        if not p: continue
        mm=re.search(r'ret=(-?\d+)',rest); ret=mm.group(1) if mm else '?'
        ms=p['msgs']
        if len(ms)==2 and ms[0][0]=='W' and ms[1][0]=='R':
            reg=ms[0][1]; s=f"RD {reg} -> {ms[1][1]}"
        elif len(ms)==1 and ms[0][0]=='W':
            d=ms[0][1].split('-'); s=f"WR {d[0]} <- {'-'.join(d[1:])}" if len(d)>1 else f"W1 {d[0]}"
        else:
            s=' '.join(f"{k}:{v}" for k,v in ms)
        out.write(f"{p['t']} {p['comm']} i2c-{bus} 0x{p['a']} {s} ret={ret}\n")
