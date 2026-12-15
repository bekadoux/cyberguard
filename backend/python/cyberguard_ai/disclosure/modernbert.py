"""Offline, explicitly research-only ModernBERT disclosure inference.

Does not implement the genuine-intake Classifier contract or stage_one risk
thresholds. No database writes, external requests, or training-cache imports.
Run in the existing ML environment, with the pinned encoder already cached.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

import torch
from torch import nn
from torch.nn import functional as F
from safetensors.torch import load_file, save_file

MODEL = 'answerdotai/ModernBERT-large'
REVISION = '45bb4654a4d5aaff24dd11d4781fa46d39bf8c13'
TRANSFORMERS_VERSION = '4.57.6'
Q_FORMAT = 'cyberguard-research-qv-v1'
D_FORMAT = 'cyberguard-research-deep-plus-v1'
WIDTH = 1024
MAX_TEXT = 10000
MAX_LENGTH = 512


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def head_for(fmt: str) -> nn.Sequential:
    if fmt == Q_FORMAT:
        return nn.Sequential(nn.Dropout(.2), nn.Linear(WIDTH,256), nn.GELU(), nn.Dropout(.2), nn.Linear(256,2))
    require(fmt == D_FORMAT, 'Unknown artifact format')
    layers = [nn.Dropout(.4)]
    for a,b in [(WIDTH,512),(512,256),(256,64)]:
        layers.extend([nn.Linear(a,b),nn.GELU(),nn.Dropout(.4)])
    layers.append(nn.Linear(64,2))
    return nn.Sequential(*layers)


class QVLoRA(nn.Module):
    """Independent Q/V adapter arithmetic matches the research trainer."""
    def __init__(self, base: nn.Linear, rank: int, alpha: int):
        super().__init__()
        d = base.in_features
        require(base.out_features == 3*d and rank == 16 and alpha == 32, 'Unexpected QKV layout')
        self.base = base.requires_grad_(False)
        self.width = d
        self.scale = alpha / rank
        for name in ('q','v'):
            self.register_buffer(name+'_a', torch.zeros(rank,d,device=base.weight.device,dtype=torch.float32))
            self.register_buffer(name+'_b', torch.zeros(d,rank,device=base.weight.device,dtype=torch.float32))

    def forward(self, x):
        q,k,v = self.base(x).split(self.width,dim=-1)
        with torch.autocast(device_type=x.device.type,enabled=False):
            xf=x.float()
            dq=F.linear(F.linear(xf,self.q_a),self.q_b)*self.scale
            dv=F.linear(F.linear(xf,self.v_a),self.v_b)*self.scale
            return torch.cat(((q.float()+dq).to(q.dtype),k,(v.float()+dv).to(v.dtype)),dim=-1)


def read_manifest(path: Path) -> dict:
    require(path.is_file() and path.stat().st_size <= 1024*1024,'Missing or oversized manifest')
    def reject_constant(s):
        raise ValueError('Nonfinite JSON constant: '+s)
    m=json.loads(path.read_text(encoding='utf-8'),parse_constant=reject_constant)
    require(isinstance(m,dict),'Invalid manifest')
    require(m.get('format') in (Q_FORMAT,D_FORMAT),'Unsupported research artifact')
    require(m.get('production_eligible') is False and type(m.get('verified_intake_pairs')) is int and m['verified_intake_pairs']==0,
            'Unexpected research eligibility')
    require(m.get('historical_test_independent') is False,'Unexpected test provenance')
    require(m.get('model')==MODEL and m.get('revision')==REVISION and m.get('labels')==['Potentially','Yes'],'Model/revision/labels mismatch')
    return m


@dataclass
class ResearchWeights:
    head: nn.Sequential
    mean: torch.Tensor
    scale: torch.Tensor
    adapters: dict[str,torch.Tensor]
    rank: int
    seed: int
    threshold: float
    fmt: str
    weights_sha256: str

    @classmethod
    def load(cls, directory: str | Path):
        directory=Path(directory)
        m=read_manifest(directory/'manifest.json')
        fmt=m['format']; rank=0
        if fmt==Q_FORMAT:
            c=m['config']; rank=c['rank']; seed=c['seed']; threshold=m['validation']['threshold_yes']
            require(type(rank) is int and rank in (0,16) and c['alpha']==2*rank and c['blocks']==4 and c['transformers']==TRANSFORMERS_VERSION,'Adapter config mismatch')
            require(m['base_dtype']=='float16' and m['max_length']==512 and m['padding']=='right_multiple_8' and m['attention']=='sdpa' and m['reference_compile'] is False and m['pool']=='masked_mean_fp32','Encoder config mismatch')
            require(type(seed) is int and seed in (42,43,44),'Unexpected seed')
        else:
            seed=m['seed']; threshold=m['threshold_yes']; e=m['embedding_metadata']
            require(m['hidden']==[512,256,64] and m['activation']=='GELU' and m['head_config']=={'dropout':.4,'lr':.0003,'weight_decay':.1},'Deep+ config mismatch')
            require(e['model']==MODEL and e['revision']==REVISION and e['version']=='frozen-sdpa-fp16-v1' and e['max_length']==512 and e['padding']=='dynamic_multiple_8' and e['pooling']=='masked_mean_fp32' and e['transformers']==TRANSFORMERS_VERSION and e['text_column']=='masked_text','Embedding metadata mismatch')
            require(type(seed) is int and seed in (42,43,44,45,46),'Unexpected seed')
        require(type(threshold) in (float,int) and math.isfinite(threshold) and 0<threshold<1,'Invalid threshold')
        weights=directory/'model.safetensors'
        require(weights.is_file() and weights.stat().st_size<=4*1024*1024,'Missing or oversized weights')
        require(hashlib.sha256(weights.read_bytes()).hexdigest()==m['weights_sha256'],'Weights SHA-256 mismatch')
        tensors=load_file(str(weights),device='cpu')
        head=head_for(fmt)
        shapes={f'head.{k}':tuple(v.shape) for k,v in head.state_dict().items()}
        shapes.update({'scaler.mean':(WIDTH,),'scaler.scale':(WIDTH,)})
        adapters={}
        if rank:
            for i in range(24,28):
                for name in ('q_a','q_b','v_a','v_b'):
                    k=f'layers.{i}.attn.Wqkv.{name}'
                    shapes[k]=(rank,WIDTH) if name.endswith('_a') else (WIDTH,rank)
        require(set(tensors)==set(shapes),'Unexpected tensor keys')
        for k,shape in shapes.items():
            t=tensors[k]; dtype=torch.float64 if fmt==D_FORMAT and k.startswith('scaler.') else torch.float32
            require(tuple(t.shape)==shape and t.dtype==dtype and bool(torch.isfinite(t).all()),'Invalid tensor: '+k)
            if k.startswith('layers.'):
                adapters[k]=t
        mean=tensors['scaler.mean'].float(); scale=tensors['scaler.scale'].float()
        require(bool(torch.isfinite(mean).all() and torch.isfinite(scale).all() and (scale>0).all()),'Invalid FP32 scaler')
        head.load_state_dict({k:tensors['head.'+k] for k in head.state_dict()},strict=True)
        return cls(head.requires_grad_(False).eval(),mean,scale,adapters,rank,seed,float(threshold),fmt,m['weights_sha256'])

    @torch.inference_mode()
    def score_embeddings(self, pooled: torch.Tensor) -> torch.Tensor:
        require(pooled.ndim==2 and pooled.shape[1]==WIDTH and bool(torch.isfinite(pooled).all()),'Invalid pooled embeddings')
        logits=self.head((pooled.float()-self.mean)/self.scale)
        require(bool(torch.isfinite(logits).all()),'Nonfinite logits')
        return logits.softmax(dim=1)[:,1]


def select_runtime(requested: str = 'auto') -> tuple[torch.device, torch.dtype]:
    """Auto chooses visible CUDA, otherwise CPU; explicit CUDA fails closed."""
    require(requested in ('auto', 'cpu', 'cuda'), 'Device must be auto, cpu or cuda')
    if requested == 'cpu':
        return torch.device('cpu'), torch.float32
    if torch.cuda.is_available():
        return torch.device('cuda'), torch.float16
    require(requested != 'cuda', 'CUDA requested but unavailable')
    return torch.device('cpu'), torch.float32


class ResearchModernBERT:
    """Full encoder, CUDA FP16 or CPU FP32, no prefix cache."""
    def __init__(self, artifact: str | Path, device: str = 'auto'):
        import transformers
        from transformers import AutoModel, AutoTokenizer
        require(transformers.__version__==TRANSFORMERS_VERSION,'Transformers version mismatch')
        self.device, self.dtype = select_runtime(device)
        self.weights=ResearchWeights.load(artifact)
        self.tokenizer=AutoTokenizer.from_pretrained(MODEL,revision=REVISION,local_files_only=True,trust_remote_code=False)
        require(self.tokenizer.padding_side=='right','Expected right padding')
        self.model=AutoModel.from_pretrained(MODEL,revision=REVISION,local_files_only=True,trust_remote_code=False,
            dtype=self.dtype,attn_implementation='sdpa',reference_compile=False,low_cpu_mem_usage=True,use_safetensors=True).requires_grad_(False).to(self.device).eval()
        require(self.model.config.hidden_size==WIDTH and len(self.model.layers)==28,'Unexpected encoder architecture')
        if self.weights.rank:
            with torch.no_grad():
                for i in range(24,28):
                    attn=self.model.layers[i].attn
                    wrapper=QVLoRA(attn.Wqkv,16,32)
                    for n in ('q_a','q_b','v_a','v_b'):
                        getattr(wrapper,n).copy_(self.weights.adapters[f'layers.{i}.attn.Wqkv.{n}'])
                    attn.Wqkv=wrapper
        self.model.eval()
        # Deep+ was trained/evaluated on a CPU head; keep that arithmetic.
        if self.weights.fmt==Q_FORMAT:
            self.weights.head.to(self.device); self.weights.mean=self.weights.mean.to(self.device); self.weights.scale=self.weights.scale.to(self.device)

    @torch.inference_mode()
    def predict(self,text: str) -> dict:
        require(isinstance(text,str) and 0<len(text.strip()) and len(text)<=MAX_TEXT,'Empty or oversized input')
        # Raw demo text, not a validated genuine-intake preprocessing policy.
        b=self.tokenizer(text,return_tensors='pt',truncation=True,max_length=MAX_LENGTH,padding=True,pad_to_multiple_of=8).to(self.device)
        h=self.model(**b).last_hidden_state
        mask=b['attention_mask'].unsqueeze(-1).float()
        pooled=(h.float()*mask).sum(1)/mask.sum(1).clamp_min(1)
        if self.weights.fmt==D_FORMAT:
            pooled=pooled.cpu()
        score=float(self.weights.score_embeddings(pooled)[0])
        require(math.isfinite(score) and 0<=score<=1,'Invalid score')
        return {'research_only':True,'production_eligible':False,'verified_intake_pairs':0,'format':self.weights.fmt,
            'seed':self.weights.seed,'rank':self.weights.rank,'model':MODEL,'revision':REVISION,
            'weights_sha256':self.weights.weights_sha256,
            'yes_score':score,'historical_validation_threshold':self.weights.threshold,
            'experimental_label':'Yes' if score>=self.weights.threshold else 'Potentially',
            'runtime_device':self.device.type,'runtime_dtype':str(self.dtype).removeprefix('torch.'),
            'warning':'Historical VCDB research score; not calibrated for genuine intake, not a verified outcome or risk decision.'}


def self_test():
    import tempfile
    torch.manual_seed(42); torch.set_num_threads(2)
    base=nn.Linear(16,48); x=torch.randn(2,3,16); expected=base(x)
    adapter=QVLoRA(base,16,32)
    require(torch.equal(adapter(x),expected),'Zero adapter mismatch')
    adapter.q_a.fill_(.01); adapter.q_b.fill_(.01); adapter.v_a.fill_(.02); adapter.v_b.fill_(.02)
    actual=adapter(x)
    require(torch.equal(actual[...,16:32],expected[...,16:32]) and not torch.equal(actual[...,:16],expected[...,:16]) and not torch.equal(actual[...,32:],expected[...,32:]),'Q/V mapping mismatch')
    for fmt,rank in [(Q_FORMAT,0),(Q_FORMAT,16),(D_FORMAT,0)]:
        h=head_for(fmt).eval(); t={'head.'+k:v.clone() for k,v in h.state_dict().items()}
        dtype=torch.float64 if fmt==D_FORMAT else torch.float32
        t.update({'scaler.mean':torch.zeros(WIDTH,dtype=dtype),'scaler.scale':torch.ones(WIDTH,dtype=dtype)})
        if rank:
            for i in range(24,28):
                for n in ('q_a','q_b','v_a','v_b'):
                    t[f'layers.{i}.attn.Wqkv.{n}']=torch.zeros((rank,WIDTH) if n.endswith('_a') else (WIDTH,rank))
        with tempfile.TemporaryDirectory() as d:
            d=Path(d); p=d/'model.safetensors'; save_file(t,str(p)); m=dict(format=fmt,production_eligible=False,verified_intake_pairs=0,historical_test_independent=False,model=MODEL,revision=REVISION,labels=['Potentially','Yes'],weights_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
            if fmt==Q_FORMAT:
                m.update(config=dict(rank=rank,alpha=2*rank,blocks=4,transformers=TRANSFORMERS_VERSION,seed=42),validation={'threshold_yes':.7},base_dtype='float16',max_length=512,padding='right_multiple_8',attention='sdpa',reference_compile=False,pool='masked_mean_fp32')
            else:
                m.update(seed=42,threshold_yes=.7,hidden=[512,256,64],activation='GELU',head_config={'dropout':.4,'lr':.0003,'weight_decay':.1},embedding_metadata=dict(model=MODEL,revision=REVISION,version='frozen-sdpa-fp16-v1',max_length=512,padding='dynamic_multiple_8',pooling='masked_mean_fp32',transformers=TRANSFORMERS_VERSION,text_column='masked_text'))
            (d/'manifest.json').write_text(json.dumps(m)); w=ResearchWeights.load(d); z=torch.randn(2,WIDTH)
            require(torch.equal(w.score_embeddings(z),h(z).softmax(1)[:,1]),'Head replay mismatch')
            m['weights_sha256']='0'*64; (d/'manifest.json').write_text(json.dumps(m))
            try: ResearchWeights.load(d)
            except ValueError as exc: require('SHA-256' in str(exc),'Wrong rejection')
            else: raise AssertionError('Corrupt checksum accepted')
    print('Synthetic head/scaler, Q/V mapping and checksum rejection: PASS')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--self-test',action='store_true'); g.add_argument('--verify-artifacts',type=Path); g.add_argument('--artifact',type=Path)
    p.add_argument('--device', choices=('auto','cpu','cuda'), default=os.environ.get('AI_DISCLOSURE_RESEARCH_DEVICE','auto'))
    p.add_argument('--text'); a=p.parse_args(); torch.set_num_threads(2)
    if a.self_test:
        self_test()
    elif a.verify_artifacts:
        paths=sorted(a.verify_artifacts.glob('*/*/manifest.json'))
        require(len(paths)==11,'Expected all 11 research manifests')
        for path in paths:
            w=ResearchWeights.load(path.parent); print(f'{path.parent.relative_to(a.verify_artifacts)}: PASS | threshold={w.threshold}',flush=True)
        print('11/11 artifact metadata and tensors: PASS')
    else:
        require(a.text is not None,'--text required with --artifact')
        print(json.dumps(ResearchModernBERT(a.artifact, device=a.device).predict(a.text),indent=2,allow_nan=False))


if __name__=='__main__':
    main()
