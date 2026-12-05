# Independent re-check scripts. Run with python -I from this folder; the paths at the top of each script must be set
# to your copies of the pinned data sets. file_facts.py, gap.py, bnstats.py (-> bnstats.npz), then bnan.py, bnhalves.py, bnbatch.py.
exec(open("bnan.py").read().split("rng=np.random.default_rng(2024)")[0])
rng=np.random.default_rng(5)
M,V=S['dc_train']; N=M[0].shape[0]
def fullsim(Mx,Vx,idx,n):
    return sim(Mx,Vx,rng,n,idx)
def stats_vs(sims,ex):
    return np.array([[dist(sims[l][0][i],sims[l][1][i],*ex[l]) for i in range(len(sims[l][0]))] for l in range(L)])
def test(sims_obs,Mc,Vc,idx_c,ncn=400):
    ex=[( (Mc[l][idx_c]*PV[None,:,None]).sum(1).mean(0),(Vc[l][idx_c]*PV[None,:,None]).sum(1).mean(0)) for l in range(L)]
    nullsims=sim(Mc,Vc,rng,ncn,idx_c)
    null=stats_vs(nullsims,ex); med=np.median(null,1)
    obs=stats_vs(sims_obs,ex)
    pm=lambda o,n:(1+(n>=o).sum())/(1+len(n))
    m_null=null.mean(0); e_null=(null/med[:,None]).mean(0)
    m_obs=obs.mean(0); e_obs=(obs/med[:,None]).mean(0)
    pmv=np.array([pm(o,m_null) for o in m_obs]); pev=np.array([pm(o,e_null) for o in e_obs])
    return (pmv<=0.05).mean(),(pev<=0.05).mean()
for split in range(3):
    perm=rng.permutation(N); A=perm[:150]; B=perm[150:]
    sA=sim(M,V,rng,300,A)
    print('split',split,'A->B reject (mean4, equalised): %.3f %.3f'%test(sA,M,V,B))
    print('   A->A (self, sanity)      : %.3f %.3f'%test(sA,M,V,A))
    Mt,Vt=S['dc_test']; print('   A->DeepCrack test        : %.3f %.3f'%test(sA,Mt,Vt,np.arange(Mt[0].shape[0])))
    Mc,Vc=S['crack500']; print('   A->CRACK500              : %.3f %.3f'%test(sA,Mc,Vc,np.arange(Mc[0].shape[0])))
