"""List or unpack a CRI .cpk art archive: python3 extract_cpk.py FILE [OUTDIR]"""
import struct,sys
from pathlib import Path
def utf(d):
    if d[:4]!=b'@UTF':
        m=0x655f;o=bytearray()
        for x in d:o.append(x^(m&255));m=m*0x4115&0xffffffff
        d=bytes(o)
    assert d[:4]==b'@UTF';b=d[8:]
    ro,so,do,_,nc,rl,nr=struct.unpack_from('>IIIIHHI',b,0) if 0 else (*struct.unpack_from('>IIII',b,0),*struct.unpack_from('>HHI',b,16))
    ro&=0xffff
    s=lambda o:b[so+o:b.index(0,so+o)].decode('utf8','replace')
    F={0:'B',1:'b',2:'H',3:'h',4:'I',5:'i',6:'Q',7:'q',8:'f',9:'d',10:'I',11:'II'}
    def val(t,p):
        f='>'+F[t];v=struct.unpack_from(f,b,p);n=struct.calcsize(f)
        return (s(v[0]) if t==10 else b[do+v[0]:do+v[0]+v[1]] if t==11 else v[0]),n
    p=24;cols=[]
    for _ in range(nc):
        fl=b[p];n=s(struct.unpack_from('>I',b,p+1)[0]);p+=5;c=None
        if fl&0xf0==0x30:c,k=val(fl&15,p);p+=k
        cols.append((n,fl,c))
    out=[]
    for r in range(nr):
        p=ro+r*rl;row={}
        for n,fl,c in cols:
            if fl&0xf0==0x50:row[n],k=val(fl&15,p);p+=k
            else:row[n]=c
        out.append(row)
    return out
def layla(d):
    us,hs=struct.unpack_from('<II',d,8);src=d[16:16+hs];out=bytearray(us);pos=us;ip=hs;bits=0;left=0
    def get(n):
        nonlocal ip,bits,left
        while left<n:ip-=1;bits=bits<<8|src[ip];left+=8
        left-=n;v=bits>>left&((1<<n)-1);bits&=(1<<left)-1;return v
    while pos>0:
        if get(1):
            o=get(13)+3;n=3
            for w in(2,3,5):
                v=get(w);n+=v
                if v!=(1<<w)-1:break
            else:
                while True:
                    v=get(8);n+=v
                    if v!=255:break
            for _ in range(n):
                pos-=1;out[pos]=out[pos+o]
        else:pos-=1;out[pos]=get(8)
    return d[16+hs:16+hs+256]+bytes(out)
PLAIN=(b'CRILAYLA',b'\x89PNG',b'\xff\xd8')
def unscramble(raw,name):
    # Same transform as source/exvius/decode_gl9_member.py
    h=0
    for c in name.encode():h=(31*h+c)&0xffffffff
    half=len(raw)//2;off=half+len(raw)%2;out=bytearray(raw)
    for i in range(half):
        k=((h>>8*(i%4)&255)+i+i//255)&255
        out[i]=raw[i+off]^k;out[i+off]=raw[i]^k^255
    return bytes(out)
def read(path):
    d=Path(path).read_bytes();sec=lambda o:utf(d[o+16:o+16+struct.unpack_from('<Q',d,o+8)[0]])
    h=sec(0)[0]
    base=min(h['TocOffset'],h['ContentOffset'])
    for r in sec(h['TocOffset']):
        x=d[base+r['FileOffset']:base+r['FileOffset']+r['FileSize']]
        # Some members flagged as encrypted (-1) are stored plain, so test the bytes too.
        if str(r.get('UserString')).startswith('CRI_CFATTR:') and r['UserString'].endswith('-1') and not x.startswith(PLAIN):x=unscramble(x,r['FileName'])
        if x[:8]==b'CRILAYLA':x=layla(x)
        assert len(x)==r['ExtractSize'],(r,len(x))
        yield (r['DirName']+'/' if r['DirName'] else '')+r['FileName'],x
if __name__=='__main__':
    for n,x in read(sys.argv[1]):
        print(len(x),n,x[:4])
        if len(sys.argv)>2:
            p=(Path(sys.argv[2])/n).resolve();assert p.is_relative_to(Path(sys.argv[2]).resolve())
            p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(x)
