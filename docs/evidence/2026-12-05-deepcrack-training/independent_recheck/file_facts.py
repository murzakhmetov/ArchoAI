# Independent re-check scripts. Run with python -I from this folder; the paths at the top of each script must be set
# to your copies of the pinned data sets. file_facts.py, gap.py, bnstats.py (-> bnstats.npz), then bnan.py, bnhalves.py, bnbatch.py.
import pickle, io, struct, hashlib, collections, numpy as np, sys
P='/path/to/ArchoAI/scripts/scripts/pretrained_net_G.pth'
raw=open(P,'rb').read()
print(len(raw), hashlib.sha256(raw).hexdigest())
print('blob', hashlib.sha1(b'blob %d\0'%len(raw)+raw).hexdigest())
f=io.BytesIO(raw)
class Stor:
    def __init__(s,n): s.n=n
class U(pickle.Unpickler):
    glob=set()
    def find_class(s,m,n):
        U.glob.add((m,n))
        if (m,n)==('collections','OrderedDict'): return collections.OrderedDict
        if m=='torch._utils' and n=='_rebuild_tensor_v2':
            return lambda st,off,size,stride,rg,hooks: ('T',st,off,tuple(size),tuple(stride),rg,hooks)
        if m=='torch' and n in('FloatStorage','LongStorage'): return n
        raise Exception((m,n))
    def persistent_load(s,pid):
        return pid
magic=pickle.load(f); proto=pickle.load(f); sysinfo=pickle.load(f)
print(hex(magic),proto,sysinfo)
p0=f.tell()
u=U(f); obj=u.load(); p1=f.tell()
print('main pickle',p0,p1-1 if False else p1, U.glob)
keys=pickle.load(f); print(len(keys), keys[:2], 'keys end', f.tell())
# storage info from persistent ids
tens={}
for k,v in obj.items(): print(len(obj), type(obj))
# read storages in key order
stor={}
pids={}
for k,v in obj.items():
    pid=v[1]; pids[pid[2]]=pid
print('meta', len(getattr(obj,'_metadata',{})), collections.Counter(v.get('version') for v in getattr(obj,'_metadata',{}).values()))
# pid structure
k0=list(obj)[0]; print(k0, obj[k0][1])
arrs={}; pos=f.tell()
for key in keys:
    n=struct.unpack('<q',f.read(8))[0]; assert n==pids[key][4]
    dt=pids[key][1] if key in pids else None
    arrs[key]=None
    typ=pids[key][1]
    dtype='<f4' if 'Float' in str(typ) else '<i8'
    sz=4 if dtype=='<f4' else 8
    arrs[key]=np.frombuffer(f.read(n*sz),dtype=dtype)
print('trailing', len(raw)-f.tell())
tot=0; nb=set(); bn=[]; shapes={}
fl=0;i64=0; names=list(obj)
for k,v in obj.items():
    _,st,off,size,stride,rg,hooks=v
    a=arrs[st[2]]
    assert off==0 and rg is False and hooks is None, (k,off,rg,hooks)
    cnt=int(np.prod(size)); tot+=cnt; 
    assert a.size==cnt
    if a.dtype==np.int64: i64+=1; nb.add(int(a[0]))
    else: fl+=1
    shapes[k]=size
    if k.endswith('.weight') and len(size)==1: bn.append(a)
print('tensors',len(obj),'elements',tot,'f32',fl,'i64',i64,'nbt',nb)
print('shared storages', len(pids)!=len(obj) , len(set(v[1][2] for v in obj.values())))
bnw=np.concatenate(bn); print('bn layers',len(bn),'scales',bnw.size,bnw.mean(),[round(float(b.mean()),6) for b in bn][:3], min(b.mean() for b in bn), max(b.mean() for b in bn), min(b.std() for b in bn),max(b.std() for b in bn))
bb=[v for k,v in obj.items() if k.endswith('.bias') and len(v[3])==1]
print('max|beta|', max(np.abs(arrs[v[1][2]]).max() for v in bb))
convs=[k for k,v in obj.items() if len(v[3])==4]; print(len(convs),'conv', [ (k,shapes[k]) for k in convs if shapes[k][0]==1])
print([k for k in obj][:12])
print('storage keys range', min(map(int,keys)), max(map(int,keys)))
import json; json.dump({k:list(v) for k,v in shapes.items()}, open('shapes.json','w'))
np.savez('convs.npz', **{k:arrs[obj[k][1][2]].reshape(shapes[k]) for k in obj if '.' in k and (len(shapes[k])==4)})
