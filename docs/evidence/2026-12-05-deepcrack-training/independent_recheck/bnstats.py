# Independent re-check scripts. Run with python -I from this folder; the paths at the top of each script must be set
# to your copies of the pinned data sets. file_facts.py, gap.py, bnstats.py (-> bnstats.npz), then bnan.py, bnhalves.py, bnbatch.py.
import sys, os, numpy as np, cv2, torch
sys.path.insert(0,'/path/to/ArchoAI/scripts/scripts')
torch.set_num_threads(2)
from util.models.deepcrack_networks import DeepCrackNet
D='/path/to/forensics/'
ck=torch.load('/path/to/ArchoAI/scripts/scripts/pretrained_net_G.pth',map_location='cpu',weights_only=True)
net=DeepCrackNet(3,1,64,'batch'); print(net.load_state_dict(ck,strict=True)); net.train()
bns=[net.conv1[1],net.conv1[4],net.conv2[1],net.conv2[4]]
rec=[]
for b in bns: b.register_forward_hook(lambda m,i,o: rec.append((i[0].mean((0,2,3)).detach().numpy().astype(np.float64), i[0].var((0,2,3),unbiased=True).detach().numpy().astype(np.float64))))
def stats(path):
    img=cv2.cvtColor(cv2.imread(path,cv2.IMREAD_UNCHANGED),cv2.COLOR_BGR2RGB)
    img=cv2.resize(img,(256,256),interpolation=cv2.INTER_CUBIC)
    out=[]
    for v in (img,np.fliplr(img),np.flipud(img)):   # none, left-right, up-down
        t=torch.from_numpy(np.ascontiguousarray(v)).float().div(255).sub(0.5).div(0.5).permute(2,0,1)[None]
        rec.clear()
        with torch.no_grad(): net.maxpool(net.conv1(t)) if False else None
        with torch.no_grad():
            h=net.conv1(t); h=net.maxpool(h); h=net.conv2(h)
        out.append([np.stack([r[0] for r in rec]) if False else None])
        out[-1]=[ (m,v_) for m,v_ in rec]
    return out
def collect(paths):
    # arrays [layer] -> (N,3,C) means and vars
    M=[[] for _ in bns]; V=[[] for _ in bns]
    for p in paths:
        o=stats(p)
        for l in range(4):
            M[l].append(np.stack([o[k][l][0] for k in range(3)])); V[l].append(np.stack([o[k][l][1] for k in range(3)]))
    return [np.stack(x) for x in M],[np.stack(x) for x in V]
sets={}
R=D+'data/DeepCrack/'
sets['dc_train']=[R+'train_img/'+n for n in sorted(os.listdir(R+'train_img'))]
sets['dc_test']=[R+'test_img/'+n for n in sorted(os.listdir(R+'test_img'))]
c5=D+'src/CrackDataset/crack500/train/'; nm=sorted(os.listdir(c5)); rng=np.random.default_rng(7)
sets['crack500']=[c5+nm[i] for i in sorted(rng.choice(len(nm),200,replace=False))]
cf=D+'data/CrackForest-dataset/image/'; sets['cfd']=[cf+n for n in sorted(os.listdir(cf)) if n.endswith('.jpg')]
out={}
for k,p in sets.items():
    M,V=collect(p); print(k,len(p),flush=True)
    for l in range(4): out[f'{k}_M{l}']=M[l]; out[f'{k}_V{l}']=V[l]
for l,n in enumerate(['conv1.1','conv1.4','conv2.1','conv2.4']):
    out[f'stored_M{l}']=ck[n+'.running_mean'].numpy().astype(np.float64); out[f'stored_V{l}']=ck[n+'.running_var'].numpy().astype(np.float64)
np.savez(D+'check/bnstats.npz',**out)
