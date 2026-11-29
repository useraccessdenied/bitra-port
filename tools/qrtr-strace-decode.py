import re,sys,struct,glob,collections
def unesc(s):
    out=bytearray();i=0
    while i<len(s):
        if s[i]=='\\' and i+1<len(s):
            c=s[i+1]
            if c=='x': out.append(int(s[i+2:i+4],16)); i+=4; continue
            m={'n':10,'r':13,'t':9,'"':34,'\\':92}
            if c in m: out.append(m[c]); i+=2; continue
        out.append(ord(s[i])); i+=1
    return bytes(out)
R=re.compile(r'^(\d+)\s+([\d:.]+) (sendto|recvfrom|sendmsg|recvmsg)\((\d+), "((?:[^"\\]|\\.)*)"(?:\.\.\.)?, .*?(?:sa_data="((?:[^"\\]|\\.)*)"|NULL)')
def parse(files):
    ev=[]
    for f in files:
        for l in open(f,errors='replace'):
            m=R.match(l)
            if not m: continue
            tid,ts,call,fd,data,sa=m.groups()
            try: d=unesc(data); a=unesc(sa) if sa else b''
            except Exception: continue
            if len(a)>=10: node=struct.unpack('<I',a[2:6])[0]; port=struct.unpack('<I',a[6:10])[0]
            else: node=-1; port=0xfffffffe
            ev.append((ts,f.split('/')[-1],call,fd,node,port,d))
    ev.sort(key=lambda e:e[0]); return ev
if __name__=='__main__':
    ev=parse(sys.argv[1:])
    # ctrl packets: cmd NEW_SERVER=4
    svc={}
    for ts,f,c,fd,node,port,d in ev:
        if node==-1 and len(d)==20:
            cmd,t,i,n,p=struct.unpack('<5I',d)
            if cmd==4: svc[(n,p)]=(t,i)
    print('services:',{f'{n}:{p:#x}':f'svc{t:#x}/inst{i}' for (n,p),(t,i) in svc.items()})
