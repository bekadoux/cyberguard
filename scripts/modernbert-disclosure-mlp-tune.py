#!/usr/bin/env python3
"""Compare two prespecified Deep+ heads on existing frozen embeddings.
Historical test is exploratory; never use it for configuration selection.
"""
import argparse
import random
import runpy
from pathlib import Path
import numpy as np
import torch
from torch import nn
from sklearn.metrics import roc_auc_score

BASE = runpy.run_path(str(Path(__file__).resolve().with_name('modernbert-disclosure-mlp.py')))
CONFIGS = {'deep-plus-default': dict(dropout=.2, lr=.001, weight_decay=.01),
           'deep-plus-regularized': dict(dropout=.4, lr=.0003, weight_decay=.1)}


def head(dropout):
    layers = [nn.Dropout(dropout)]
    for a,b in [(1024,512),(512,256),(256,64)]:
        layers.extend([nn.Linear(a,b),nn.GELU(),nn.Dropout(dropout)])
    layers.append(nn.Linear(64,2))
    return nn.Sequential(*layers)


def fit(data, seed, cfg, max_epochs=50, patience=5):
    random.seed(seed); np.random.seed(seed); torch.manual_seed(seed)
    generator = torch.Generator().manual_seed(seed)
    model = head(cfg['dropout'])
    opt = torch.optim.AdamW(model.parameters(),lr=cfg['lr'],weight_decay=cfg['weight_decay'])
    x,y = data['train']; vx,vy = data['validation']
    history=[]; best_auc=-1.; best_epoch=0; best=None
    for epoch in range(1,max_epochs+1):
        model.train(); total=0.
        for ix in torch.randperm(len(x),generator=generator).split(64):
            opt.zero_grad(set_to_none=True)
            loss=nn.functional.cross_entropy(model(x[ix]),y[ix])
            BASE['require'](bool(torch.isfinite(loss)), 'Nonfinite loss')
            loss.backward(); opt.step(); total+=loss.item()*len(ix)
        auc=float(roc_auc_score(vy.numpy(),BASE['predict'](model,vx)))
        history.append(dict(epoch=epoch,train_loss=total/len(x),validation_auc=auc))
        if auc>best_auc+1e-12:
            best_auc=auc; best_epoch=epoch
            best={k:v.detach().clone() for k,v in model.state_dict().items()}
        if epoch-best_epoch>=patience: break
    model.load_state_dict(best)
    scores=BASE['predict'](model,vx)
    t=BASE['choose_threshold'](vy.numpy(),scores)
    return model,dict(seed=seed,best_epoch=best_epoch,epochs_run=len(history),history=history,
                      threshold_yes=t,validation=BASE['metrics'](vy.numpy(),scores,t)),scores


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--threads',type=int,default=2)
    p.add_argument('--self-test-only',action='store_true')
    args=p.parse_args()
    BASE['require'](1<=args.threads<=8,'threads must be 1..8')
    torch.set_num_threads(args.threads); torch.use_deterministic_algorithms(True)
    if args.self_test_only:
        rng=torch.Generator().manual_seed(7)
        data={k:(torch.randn(n,1024,generator=rng),torch.arange(n)%2) for k,n in [('train',64),('validation',16)]}
        for cfg in CONFIGS.values():
            m,r,s=fit(data,42,cfg,2,1)
            _,r2,s2=fit(data,42,cfg,2,1)
            assert np.array_equal(s,s2) and r==r2 and len(s)==16
        print('Synthetic deterministic training and metric checks: PASS'); return
    root=BASE['ROOT']; data,ids,prov=BASE['load_data'](root)
    baseline=__import__('json').loads((root/'mlp-base-v1/report.json').read_text())
    BASE['require'](baseline['status']=='complete' and baseline['provenance']['csv_sha256']==prov['csv_sha256'] and baseline['provenance']['embeddings_sha256']==prov['embeddings_sha256'],'Baseline provenance mismatch')
    BASE['require']([r['seed'] for r in baseline['runs']]==list(BASE['SEEDS']),'Baseline seeds mismatch')
    out=root/'mlp-deep-plus-v1'; out.mkdir(parents=True,exist_ok=False)
    report=dict(protocol='frozen-modernbert-large-deep-plus-v1',status='running',provenance=prov,
                script_sha256=BASE['sha256'](Path(__file__)),baseline_report_sha256=BASE['sha256'](root/'mlp-base-v1/report.json'),
                baseline_script_sha256=BASE['sha256'](Path(__file__).with_name('modernbert-disclosure-mlp.py')),
                versions=dict(torch=str(torch.__version__),numpy=np.__version__,sklearn=BASE['sklearn'].__version__),
                config=dict(hidden=[512,256,64],activation='GELU',optimizer='AdamW',batch_size=64,max_epochs=50,patience=5,threads=args.threads,seeds=BASE['SEEDS'],training_weights='uniform',checkpoint='validation ROC-AUC',threshold='validation equal-class macro-F1',scaling='train only',variants=CONFIGS),
                historical_test_independent=False,production_eligible=False,verified_intake_pairs=0,variants={})
    path=out/'report.json'; BASE['atomic_json'](path,report)
    fitted=[]
    for name,cfg in CONFIGS.items():
        runs=[]; report['variants'][name]={'runs':runs}
        for seed in BASE['SEEDS']:
            m,r,s=fit(data,seed,cfg); runs.append(r); fitted.append((name,m,r,s))
            BASE['atomic_json'](path,report)
            v=r['validation']; print(f'{name} | seed {seed} | epoch {r["best_epoch"]}/{r["epochs_run"]} | Val F1*={v["f1_equal_class"]:.4f} | AUC={v["roc_auc"]:.4f}',flush=True)
        report['variants'][name]['summary']={'validation':BASE['summarize'](runs,'validation')}
    # Decide using validation only, before historical test inference.
    candidates={'base-256':baseline['summary']['validation']['f1_equal_class']['mean']}
    candidates.update({k:v['summary']['validation']['f1_equal_class']['mean'] for k,v in report['variants'].items()})
    report['validation_selected_head']=max(candidates,key=candidates.get); report['validation_selection_scores']=candidates
    BASE['atomic_json'](path,report)
    for name,m,r,s in fitted:
        tx,ty=data['test']; ts=BASE['predict'](m,tx)
        r['test']=BASE['metrics'](ty.numpy(),ts,r['threshold_yes'])
        np.savez_compressed(out/f'{name}-seed-{r["seed"]}-scores.npz',validation_ids=ids['validation'],validation_y=data['validation'][1].numpy(),validation_yes_score=s,test_ids=ids['test'],test_y=ty.numpy(),test_yes_score=ts)
        BASE['atomic_json'](path,report)
    for name,v in report['variants'].items():
        v['summary']['test']=BASE['summarize'](v['runs'],'test')
    report['baseline_summary']=baseline['summary']; report['status']='complete'; BASE['atomic_json'](path,report)
    for name,s in [('base-256',baseline['summary'])]+[(k,v['summary']) for k,v in report['variants'].items()]:
        # A --validation-only baseline has no historical test metrics.
        for part in s:
            print(name,part, ' | '.join(f'{k}={s[part][k]["mean"]:.4f} +/- {s[part][k]["sample_sd"]:.4f}' for k in ('f1_equal_class','f1_macro','roc_auc','potentially_precision','potentially_recall')),flush=True)
    print('Validation-selected head:',report['validation_selected_head']); print('Report:',path)
    print('Research only; no deployment artifact exported.')

if __name__=='__main__': main()
