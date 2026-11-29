import re,collections,sys
L=[]
R=re.compile(r'^(\d+)\s+([\d.]+)\s+(\w+)\((.*)\)\s+=\s+(-?\d+|\?)(?:\s+\w+)?.*?<([\d.]+)>\s*$')
for l in open('hx.strace',errors='replace'):
    m=R.match(l)
    if m: L.append((int(m[1]),float(m[2]),m[3],m[4],m[5],float(m[6])))
t0=L[0][1]-8.7   # boot epoch estimate: daemon start at 8.7 s uptime
print('events',len(L),'first',round(L[0][1]-t0,2),'last',round(L[-1][1]-t0,2))
pids=collections.Counter(e[0] for e in L); print('pids',dict(pids))
# listener ioctl: the long blocking ones
io=[e for e in L if e[2]=='ioctl']
print('ioctl count',len(io),'sum dur',round(sum(e[5] for e in io),2))
big=[e for e in io if e[5]>0.5]
print('ioctl >0.5s:',[(round(e[1]-t0,1),round(e[5],1)) for e in big][:20])
# per 2-second buckets: non-ioctl syscall count, ioctl count, ioctl wait
B=collections.defaultdict(lambda:[0,0,0.0])
for e in L:
    b=int((e[1]-t0)//2)*2
    if e[2]=='ioctl': B[b][1]+=1; B[b][2]+=e[5]
    else: B[b][0]+=1
print('t(s)  other_syscalls  ioctls  ioctl_wait_s')
for b in sorted(B): print(f'{b:4d} {B[b][0]:8d} {B[b][1]:8d} {B[b][2]:8.2f}')
# file opens
op=[e for e in L if e[2]=='openat' and 'qcom/sm8250' in e[3]+'' or (e[2]=='openat' and '/odm' in e[3])]
ok=[e for e in L if e[2]=='openat' and e[4].lstrip('-').isdigit() and int(e[4])>=0 and ('bitra' in e[3] or '/odm' in e[3] or '/vendor' in e[3])]
bad=[e for e in L if e[2]=='openat' and e[4].startswith('-')]
print('served-tree opens ok',len(ok),'failed opens',len(bad))
print('first/last served open at',round(ok[0][1]-t0,1) if ok else None, round(ok[-1][1]-t0,1) if ok else None)
c=collections.Counter(re.sub(r'.*?"([^"]*)".*',r'\1',e[3]).rsplit('/',1)[-1] for e in bad)
print('failed open names (top):',c.most_common(12))
