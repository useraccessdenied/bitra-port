import sys
CT={1:'GoodCRC',2:'GotoMin',3:'Accept',4:'Reject',5:'Ping',6:'PS_RDY',7:'Get_Source_Cap',8:'Get_Sink_Cap',9:'DR_Swap',10:'PR_Swap',11:'VCONN_Swap',12:'Wait',13:'Soft_Reset',16:'Not_Supported',17:'Get_Source_Cap_Ext',18:'Get_Status',19:'FR_Swap',20:'Get_PPS_Status',21:'Get_Country_Codes',22:'Get_Sink_Cap_Ext'}
DT={1:'Source_Capabilities',2:'Request',3:'BIST',4:'Sink_Capabilities',5:'Battery_Status',6:'Alert',7:'Get_Country_Info',15:'Vendor_Defined'}
ET={1:'Source_Cap_Ext',2:'Status',3:'Get_Battery_Cap',4:'Get_Battery_Status',5:'Battery_Cap',6:'Get_Manufacturer_Info',7:'Manufacturer_Info',12:'PPS_Status'}
def pdo(w):
    t=w>>30
    if t==0: return f"Fixed {((w>>10)&0x3ff)*50}mV {(w&0x3ff)*10}mA flags={(w>>25)&0x1f:05b}"
    if t==1: return f"Battery {((w>>20)&0x3ff)*50}-{((w>>10)&0x3ff)*50}mV {(w&0x3ff)*250}mW"
    if t==2: return f"Variable {((w>>20)&0x3ff)*50}-{((w>>10)&0x3ff)*50}mV {(w&0x3ff)*10}mA"
    if (w>>28)&3==0: return f"PPS(APDO) {((w>>8)&0xff)*100}-{((w>>17)&0xff)*100}mV {(w&0x7f)*50}mA{' PwrLim' if w>>27&1 else ''}"
    return f"APDO? {w:08x}"
def dec(b,isrx,first_srccap):
    h=b[0]|b[1]<<8
    t=h&0x1f; rev=((h>>6)&3)+1; n=(h>>12)&7; ext=h>>15; pr='SRC' if h>>8&1 else 'SNK'; dr='DFP' if h>>5&1 else 'UFP'; mid=(h>>9)&7
    if ext: name=ET.get(t,f'ext{t}')
    elif n==0: name=CT.get(t,f'ctrl{t}')
    else: name=DT.get(t,f'data{t}')
    objs=[int.from_bytes(bytes(b[2+4*i:6+4*i]),'little') for i in range(n) if 6+4*i<=len(b)]
    s=f"{name} rev{rev}.0 {pr}/{dr} id{mid} n{n}"
    det=[]
    if not ext and name=='Source_Capabilities':
        det=[f"  PDO{i+1}: {o:08x} {pdo(o)}" for i,o in enumerate(objs)]
    elif not ext and name=='Sink_Capabilities':
        det=[f"  SnkPDO{i+1}: {o:08x} {pdo(o)}" for i,o in enumerate(objs)]
    elif not ext and name=='Request':
        o=objs[0]; pos=(o>>28)&7
        det=[f"  RDO {o:08x} pos={pos} op={(o>>10)&0x3ff} max={o&0x3ff} (x10mA if fixed) caps_mismatch={(o>>26)&1} usb_comm={(o>>25)&1} nosusp={(o>>24)&1} unchunked={(o>>23)&1}  pps_V={((o>>9)&0x7ff)*20}mV pps_I={(o&0x7f)*50}mA"]
    elif not ext and name=='Vendor_Defined':
        o=objs[0]; svid=o>>16; st=(o>>15)&1; cmdt=['REQ','ACK','NAK','BUSY'][(o>>6)&3]; cmd=o&0x1f
        cn={1:'DiscoverIdentity',2:'DiscoverSVIDs',3:'DiscoverModes',4:'EnterMode',5:'ExitMode',6:'Attention',16:'DP_Status',17:'DP_Configure'}.get(cmd,str(cmd))
        x=f"  VDM svid={svid:04x} {'structured v'+str(((o>>13)&3)+1)+'.0' if st else 'unstructured'} {cn} {cmdt} objs: "+' '.join(f"{q:08x}" for q in objs[1:])
        if cmd==1 and cmdt=='ACK' and len(objs)>1: x+=f"  => VID=0x{objs[1]&0xffff:04x} productType(UFP)={(objs[1]>>27)&7} (DFP)={(objs[1]>>23)&7}"
        det=[x]
    elif objs:
        det=["  objs: "+' '.join(f"{o:08x}" for o in objs)]
    return s,det
rx={}; 
import collections
lines=[l.split() for l in open(sys.argv[1])]
i=0
pending_rx_size=None; rxbuf=[]; tx={'hdr':None,'data':[]}
out=[]
for l in lines:
    ts,op,addr,val=l[0],l[1],l[2],l[3]
    by=[int(x,16) for x in val.split('-')]
    a=int(addr,16)
    if op=='read_end' and a==0x1748:
        pending_rx_size=by[0]+1; rxbuf=[]; rxts=ts
    elif op=='read_end' and 0x1780<=a<0x17a0 and pending_rx_size:
        rxbuf+=by
        if len(rxbuf)>=pending_rx_size:
            s,d=dec(rxbuf,True,None); out.append(f"{rxts} RX {s}"); out+=d; pending_rx_size=None
    elif op=='write_begin' and a==0x1760:
        tx={'hdr':by,'data':[],'ts':ts}
    elif op=='write_begin' and 0x1762<=a<0x1780 and tx.get('hdr') is not None:
        off=a-0x1762
        while len(tx['data'])<off+len(by): tx['data'].append(0)
        tx['data'][off:off+len(by)]=by
    elif op=='write_begin' and a==0x1744 and by[0]&1 and tx.get('hdr'):
        s,d=dec(tx['hdr']+tx['data'],False,None); out.append(f"{tx['ts']} TX {s}"); out+=d; tx={'hdr':None}
    elif op=='write_begin' and a==0x1744 and by[0]&0x2:
        pass
    elif op=='write_begin' and a in (0x1740,0x1746,0x174c,0x174e,0x176a,0x1772,0x177a):
        out.append(f"{ts} REG {addr}<-{val}")
print('\n'.join(out))
