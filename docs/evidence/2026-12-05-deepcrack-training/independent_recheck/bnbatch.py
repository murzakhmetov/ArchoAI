# Independent re-check scripts. Run with python -I from this folder; the paths at the top of each script must be set
# to your copies of the pinned data sets. file_facts.py, gap.py, bnstats.py (-> bnstats.npz), then bnan.py, bnhalves.py, bnbatch.py.
exec(open("bnan.py").read().split("rng=np.random.default_rng(2024)")[0])
rng=np.random.default_rng(11)
NPIX=[256*256,256*256,128*128,128*128]
st=[(Z[f'stored_M{l}'],Z[f'stored_V{l}']) for l in range(L)]
M,V=S['dc_train']; N=300
def batch_stats(l,idx,va):
    m=M[l][idx,va]; v=V[l][idx,va]; B=len(idx); n=NPIX[l]
    mb=m.mean(0); vb=((n-1)*v.sum(0)+n*((m-mb)**2).sum(0))/(B*n-1)
    return mb,vb
def expect_b(l,B,reps=3000):
    ms=[];vs=[]
    for _ in range(reps):
        idx=rng.choice(N,B,replace=False); va=rng.choice(3,B,p=PV); a,b=batch_stats(l,idx,va); ms.append(a);vs.append(b)
    return np.mean(ms,0),np.mean(vs,0)
def sim_b(B,n):
    out=[([],[]) for _ in range(L)]
    for _ in range(n):
        ph=np.concatenate([rng.permutation(N) for _ in range(2)])[:100*B].reshape(100,B); va=rng.choice(3,(100,B),p=PV)
        for l in range(L):
            bm=np.zeros((100,M[l].shape[2]));bv=np.zeros_like(bm)
            for i in range(100): bm[i],bv[i]=batch_stats(l,ph[i],va[i])
            out[l][0].append((W[:,None]*bm).sum(0)/W.sum()); out[l][1].append((W[:,None]*bv).sum(0)/W.sum())
    return [(np.array(a),np.array(b)) for a,b in out]
for B in (1,2,4):
    ex=[expect_b(l,B) for l in range(L)]
    sims=sim_b(B,300)
    obs=np.array([dist(*st[l],*ex[l]) for l in range(L)])
    null=np.array([[dist(sims[l][0][i],sims[l][1][i],*ex[l]) for i in range(300)] for l in range(L)])
    med=np.median(null,1); e_obs=(obs/med).mean(); e_null=(null/med[:,None]).mean(0); m_obs=obs.mean(); m_null=null.mean(0)
    print('batch',B,'per-layer obs',np.round(obs,4),'mean4 %.4f (null med %.4f p=%.3f)  equalised %.2f (null p95 %.2f p=%.3f)'%(m_obs,np.median(m_null),(1+(m_null>=m_obs).sum())/301,e_obs,np.percentile(e_null,95),(1+(e_null>=e_obs).sum())/301),flush=True)
