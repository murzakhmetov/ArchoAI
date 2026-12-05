# Independent re-check scripts. Run with python -I from this folder; the paths at the top of each script must be set
# to your copies of the pinned data sets. file_facts.py, gap.py, bnstats.py (-> bnstats.npz), then bnan.py, bnhalves.py, bnbatch.py.
import sys, os, json, time, numpy as np, cv2, torch
sys.path.insert(0,'/path/to/ArchoAI/scripts/scripts')
torch.set_num_threads(2)
from util.models.deepcrack_networks import DeepCrackNet
R='/path/to/forensics/data/DeepCrack/'
ck=torch.load('/path/to/ArchoAI/scripts/scripts/pretrained_net_G.pth',map_location='cpu',weights_only=True)
net=DeepCrackNet(3,1,64,'instance'); miss=net.load_state_dict(ck,strict=False); net.eval()
print(len(miss.missing_keys), len(miss.unexpected_keys), flush=True)
def run(path,size):
    b=cv2.imread(path,cv2.IMREAD_COLOR); h,w=b.shape[:2]
    x=cv2.cvtColor(b,cv2.COLOR_BGR2RGB); x=cv2.resize(x,(size,size),interpolation=cv2.INTER_CUBIC)
    t=torch.from_numpy(x).float().div(255).sub(0.5).div(0.5).permute(2,0,1)[None]
    with torch.no_grad(): out=net(t)[-1]
    fused=(torch.sigmoid(out)-0.5)/0.5
    sc=((fused[0,0].numpy()+1)/2.0*255.0).astype(np.uint8)
    return sc,(h,w)
def to_grid(sc,shape):
    h,w=shape; n=sc.shape[0]
    r=((2*np.arange(h)+1)*n)//(2*h); c=((2*np.arange(w)+1)*n)//(2*w)   # centre-aligned lookup
    return sc[r[:,None],c[None,:]]
rng=np.random.default_rng(12345)
res={}
for split in ('train','test'):
    names=sorted(os.listdir(R+split+'_img'))
    pick=sorted(rng.choice(len(names),60,replace=False)); sel=[names[i] for i in pick]
    for size in (512,256):
        tp=fp=fn=0; per=[]; tpB=fpB=fnB=0
        for n in sel:
            sc,shape=run(R+split+'_img/'+n,size)
            gt=cv2.imread(R+split+'_lab/'+os.path.splitext(n)[0]+'.png',0)>127
            pr=to_grid(sc,gt.shape)>=90
            a=int((pr&gt).sum()); b=int((pr&~gt).sum()); c=int((~pr&gt).sum())
            tp+=a;fp+=b;fn+=c; per.append(2*a/max(2*a+b+c,1))
            # variant B: GT shrunk to network grid (area), prediction at network grid
            g2=cv2.resize(gt.astype(np.float32),(size,size),interpolation=cv2.INTER_AREA)>=0.5
            p2=sc>=90
            tpB+=int((p2&g2).sum()); fpB+=int((p2&~g2).sum()); fnB+=int((~p2&g2).sum())
        res[f'{split}_{size}']=dict(n=len(sel),f1=2*tp/(2*tp+fp+fn),prec=tp/(tp+fp),rec=tp/(tp+fn),f1_B=2*tpB/(2*tpB+fpB+fnB),per=per)
        print(split,size,{k:v for k,v in res[f'{split}_{size}'].items() if k!='per'},flush=True)
json.dump(res,open('gap_res.json','w'))
