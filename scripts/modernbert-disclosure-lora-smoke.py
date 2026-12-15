"""Research-only Q/V LoRA smoke test for ModernBERT (Transformers 4.57.6)."""
import argparse
import math
import time
import torch
from torch import nn
from torch.nn import functional as F

MODEL_ID = 'answerdotai/ModernBERT-large'
REVISION = '45bb4654a4d5aaff24dd11d4781fa46d39bf8c13'


class QVLoRA(nn.Module):
    """Independent FP32 low-rank updates to Q and V; K is untouched."""
    def __init__(self, base: nn.Linear, rank: int, alpha: float):
        super().__init__()
        d = base.in_features
        if base.out_features != 3 * d or rank < 1:
            raise ValueError('Unexpected fused QKV shape or rank')
        self.base = base.requires_grad_(False)
        self.scale = alpha / rank
        self.width = d
        for name in ('q', 'v'):
            a = nn.Parameter(torch.empty(rank, d, device=base.weight.device, dtype=torch.float32))
            b = nn.Parameter(torch.zeros(d, rank, device=base.weight.device, dtype=torch.float32))
            nn.init.kaiming_uniform_(a, a=math.sqrt(5))
            self.register_parameter(name + '_a', a)
            self.register_parameter(name + '_b', b)

    def forward(self, x):
        q, k, v = self.base(x).split(self.width, dim=-1)
        # Disable autocast explicitly to keep adapter arithmetic in FP32.
        with torch.autocast(device_type=x.device.type, enabled=False):
            xf = x.float()
            dq = F.linear(F.linear(xf, self.q_a), self.q_b) * self.scale
            dv = F.linear(F.linear(xf, self.v_a), self.v_b) * self.scale
            q = (q.float() + dq).to(q.dtype)
            v = (v.float() + dv).to(v.dtype)
        return torch.cat((q, k, v), dim=-1)


def pool(hidden, mask):
    mask = mask.unsqueeze(-1).float()
    return (hidden.float() * mask).sum(1) / mask.sum(1).clamp_min(1)


def head(d):
    return nn.Sequential(nn.Dropout(.2), nn.Linear(d, 256), nn.GELU(), nn.Dropout(.2), nn.Linear(256, 2))


def self_test():
    torch.manual_seed(42)
    base = nn.Linear(16, 48)
    x = torch.randn(2, 5, 16)
    before = base(x).detach()
    layer = QVLoRA(base, 4, 8)
    assert torch.equal(layer(x), before)
    frozen = base.weight.detach().clone()
    opt = torch.optim.AdamW([p for p in layer.parameters() if p.requires_grad], lr=.01)
    for _ in range(2):
        opt.zero_grad(set_to_none=True)
        layer(x).square().mean().backward()
        opt.step()
    after = layer(x).detach()
    assert torch.equal(after[..., 16:32], before[..., 16:32])
    assert not torch.equal(after[..., :16], before[..., :16])
    assert not torch.equal(after[..., 32:], before[..., 32:])
    assert torch.equal(base.weight, frozen) and base.weight.grad is None
    print('CPU adapter self-test: PASS', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rank', type=int, default=16)
    parser.add_argument('--tokens', type=int, default=512, choices=(128, 256, 512))
    parser.add_argument('--self-test-only', action='store_true')
    args = parser.parse_args()
    self_test()
    if args.self_test_only:
        return
    import transformers
    from transformers import AutoModel, AutoTokenizer
    assert transformers.__version__ == '4.57.6'
    assert torch.cuda.is_available()
    torch.manual_seed(42)
    torch.set_num_threads(2)
    device = torch.device('cuda')
    free, total = torch.cuda.mem_get_info()
    print(f'GPU free/total: {free / 2**20:.0f}/{total / 2**20:.0f} MiB', flush=True)
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, revision=REVISION, local_files_only=True, trust_remote_code=False)
    model = AutoModel.from_pretrained(MODEL_ID, revision=REVISION, local_files_only=True, dtype=torch.float16, attn_implementation='sdpa', reference_compile=False, low_cpu_mem_usage=True, trust_remote_code=False, use_safetensors=True).requires_grad_(False).to(device).eval()
    d = model.config.hidden_size
    assert d == 1024 and len(model.layers) == 28
    texts = ['An employee reported a suspicious email and an unfamiliar login. ' * 150, 'An employee reported a misplaced laptop.']
    batches = [tokenizer(t, return_tensors='pt', truncation=True, max_length=args.tokens, padding=padding).to(device) for t, padding in [(texts[0], False), (texts[1], 'max_length')]]
    def embedding(batch):
        return pool(model(**batch).last_hidden_state, batch['attention_mask'])
    with torch.no_grad():
        refs = [embedding(b) for b in batches]
    frozen = list(model.parameters())
    versions = [p._version for p in frozen]
    adapters = []
    for i in range(24, 28):
        attn = model.layers[i].attn
        attn.Wqkv = QVLoRA(attn.Wqkv, args.rank, 2 * args.rank)
        adapters.append(attn.Wqkv)
    trainable = [p for p in model.parameters() if p.requires_grad]
    count = sum(p.numel() for p in trainable)
    assert count == 4 * 4 * d * args.rank
    print(f'Adapter trainable parameters: {count}', flush=True)
    with torch.no_grad():
        for b, ref in zip(batches, refs):
            out = embedding(b)
            assert torch.isfinite(out).all()
            torch.testing.assert_close(out, ref, rtol=0, atol=0)
    print('Zero adapter parity (padded and unpadded): PASS', flush=True)
    classifier = head(d).to(device)
    opt = torch.optim.AdamW([{'params': trainable, 'lr': .0002}, {'params': classifier.parameters(), 'lr': .001}], weight_decay=.01)
    scaler = torch.amp.GradScaler('cuda', init_scale=128.)
    torch.cuda.reset_peak_memory_stats()
    for step in range(2):
        opt.zero_grad(set_to_none=True)
        torch.cuda.synchronize()
        started = time.perf_counter()
        # Encoder stays in eval mode (dropout off); gradients are enabled.
        logits = classifier(embedding(batches[step]))
        loss = F.cross_entropy(logits, torch.tensor([step], device=device))
        scaler.scale(loss).backward()
        scaler.unscale_(opt)
        params = trainable + list(classifier.parameters())
        assert torch.isfinite(loss) and all(p.grad is not None and torch.isfinite(p.grad).all() for p in params), 'Non-finite or missing gradient'
        norm = torch.nn.utils.clip_grad_norm_(params, 1.)
        assert torch.isfinite(norm) and norm > 0
        before = [a.q_b.detach().clone() for a in adapters] + [a.v_b.detach().clone() for a in adapters]
        scaler.step(opt)
        scaler.update()
        after = [a.q_b for a in adapters] + [a.v_b for a in adapters]
        assert all(not torch.equal(p, q) for p, q in zip(before, after)), 'Adapter update missing'
        torch.cuda.synchronize()
        print(f'Step {step+1}: loss={loss.item():.5f} | grad_norm={norm.item():.5f} | time={time.perf_counter()-started:.2f}s | peak allocated={torch.cuda.max_memory_allocated()/2**20:.0f} MiB | peak reserved={torch.cuda.max_memory_reserved()/2**20:.0f} MiB', flush=True)
    assert all(not p.requires_grad and p.grad is None and p._version == v for p, v in zip(frozen, versions))
    with torch.no_grad():
        for a in adapters:
            x = torch.randn(1, 4, d, device=device, dtype=torch.float16)
            orig = a.base(x)
            changed = a(x)
            assert torch.equal(orig[..., d:2*d], changed[..., d:2*d])
            assert torch.isfinite(changed).all()
        assert not torch.equal(embedding(batches[0]), refs[0])
    print('Frozen base parameters unchanged (version counters and no gradients): PASS')
    print('K slice unchanged at fixed projection inputs: PASS')
    print('Q/V adapter updates: PASS')
    print('ModernBERT LoRA smoke test: PASS (synthetic inputs, no model saved)')


if __name__ == '__main__':
    main()
