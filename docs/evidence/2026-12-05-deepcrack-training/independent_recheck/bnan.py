# Independent re-check scripts. Run with python -I from this folder; the paths at the top of each script must be set
# to your copies of the pinned data sets. file_facts.py, gap.py, bnstats.py (-> bnstats.npz), then bnan.py, bnhalves.py, bnbatch.py.
import numpy as np, csv
Z=np.load('bnstats.npz'); L=4
PV=np.array([.5,.25,.25])
def sets():
    s={}
    for k in ('dc_train','dc_test','crack500','cfd'):
        M=[Z[f'{k}_M{l}'] for l in range(L)]; V=[Z[f'{k}_V{l}'] for l in range(L)]
        if k=='cfd': M=[m[:118] for m in M]; V=[v[:118] for v in V]   # 001..118
        s[k]=(M,V)
    s['dc_all']=([np.concatenate([s['dc_train'][0][l],s['dc_test'][0][l]]) for l in range(L)],[np.concatenate([s['dc_train'][1][l],s['dc_test'][1][l]]) for l in range(L)])
    return s
S=sets()
def expect(M,V,l): return (M[l]*PV[None,:,None]).sum(1).mean(0),(V[l]*PV[None,:,None]).sum(1).mean(0)
def symkl(m1,v1,m2,v2):
    d2=(m1-m2)**2; return (0.5*((v1+d2)/v2+(v2+d2)/v1-2)).mean()
W=0.1*0.9**np.arange(99,-1,-1)
def sim(M,V,rng,n,idx=None):
    """EMA of last 100 batches; returns per-layer (mean,var) arrays n x C"""
    N=M[0].shape[0]; out=[([],[]) for _ in range(L)]
    pool=np.arange(N) if idx is None else idx
    for _ in range(n):
        ph=rng.choice(pool,100,replace=False) if len(pool)>=100 else rng.choice(pool,100)
        va=rng.choice(3,100,p=PV)
        for l in range(L):
            out[l][0].append((W[:,None]*M[l][ph,va]).sum(0)/W.sum()); out[l][1].append((W[:,None]*V[l][ph,va]).sum(0)/W.sum())
    return [(np.array(a),np.array(b)) for a,b in out]
def dist(sm,sv,em,ev): return symkl(sm,sv,em,ev)
rng=np.random.default_rng(2024)
st=[(Z[f'stored_M{l}'],Z[f'stored_V{l}']) for l in range(L)]
res={}
print('layer distances (file vs expected), null median / p95, p  [sym-KL per channel, mean over channels]')
for k,(M,V) in S.items():
    ex=[expect(M,V,l) for l in range(L)]
    sims=sim(M,V,rng,1000)
    obs=[dist(*st[l],*ex[l]) for l in range(L)]
    null=np.array([[dist(sims[l][0][i],sims[l][1][i],*ex[l]) for i in range(1000)] for l in range(L)])   # L x n
    med=np.median(null,1)
    meand_obs=np.mean(obs); meand_null=null.mean(0)
    eq_obs=np.mean(np.array(obs)/med); eq_null=(null/med[:,None]).mean(0)
    p=lambda o,n:(1+(n>=o).sum())/(1+len(n))
    print(f'{k:9s} per-layer obs',np.round(obs,4),'null med',np.round(med,4),'p95',np.round(np.percentile(null,95,axis=1),4),
          '| mean4 obs %.4f med %.4f p=%.4f | equalised obs %.2f p95 %.2f p=%.4f'%(meand_obs,np.median(meand_null),p(meand_obs,meand_null),eq_obs,np.percentile(eq_null,95),p(eq_obs,eq_null)))
