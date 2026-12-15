"""Device selection and tensor placement without downloading the encoder."""
import sys
from types import SimpleNamespace

import pytest

torch = pytest.importorskip('torch')
pytest.importorskip('safetensors')
from cyberguard_ai.disclosure import modernbert as mb


@pytest.mark.parametrize('requested,available,device,dtype', [
    ('auto', False, 'cpu', torch.float32),
    ('auto', True, 'cuda', torch.float16),
    ('cpu', True, 'cpu', torch.float32),
    ('cuda', True, 'cuda', torch.float16),
])
def test_select_runtime(monkeypatch, requested, available, device, dtype):
    monkeypatch.setattr(torch.cuda, 'is_available', lambda: available)
    actual, precision = mb.select_runtime(requested)
    assert actual.type == device and precision == dtype


@pytest.mark.parametrize('requested', ['cuda', 'invalid'])
def test_invalid_or_unavailable_device(monkeypatch, requested):
    monkeypatch.setattr(torch.cuda, 'is_available', lambda: False)
    with pytest.raises(ValueError):
        mb.select_runtime(requested)


@pytest.mark.parametrize('fmt,rank', [(mb.D_FORMAT, 0), (mb.Q_FORMAT, 0), (mb.Q_FORMAT, 16)])
def test_cpu_prediction_with_synthetic_encoder(monkeypatch, fmt, rank):
    monkeypatch.setattr(torch.cuda, 'is_available', lambda: False)
    adapters = {}
    if rank:
        for i in range(24, 28):
            for name in ('q_a', 'q_b', 'v_a', 'v_b'):
                shape = (rank, mb.WIDTH) if name.endswith('_a') else (mb.WIDTH, rank)
                adapters[f'layers.{i}.attn.Wqkv.{name}'] = torch.full(shape, .001)
    weights = mb.ResearchWeights(mb.head_for(fmt).eval(), torch.zeros(mb.WIDTH),
                                 torch.ones(mb.WIDTH), adapters, rank, 42, .7, fmt, 'a' * 64)
    monkeypatch.setattr(mb.ResearchWeights, 'load', lambda _: weights)

    class Encoder(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.config = SimpleNamespace(hidden_size=mb.WIDTH)
            self.layers = torch.nn.ModuleList([torch.nn.Identity() for _ in range(28)])
            if rank:
                for i in range(24, 28):
                    self.layers[i].attn = torch.nn.Module()
                    self.layers[i].attn.Wqkv = torch.nn.Linear(mb.WIDTH, 3 * mb.WIDTH)

        def forward(self, input_ids, attention_mask):
            assert input_ids.device.type == attention_mask.device.type == 'cpu'
            h = torch.ones(1, input_ids.shape[1], mb.WIDTH)
            if rank:
                for i in range(24, 28):
                    h = self.layers[i].attn.Wqkv(h)[..., :mb.WIDTH]
            return SimpleNamespace(last_hidden_state=h)

    class Batch(dict):
        def to(self, device):
            assert device.type == 'cpu'
            return Batch({k: v.to(device) for k, v in self.items()})

    class Tokenizer:
        padding_side = 'right'
        def __call__(self, *args, **kwargs):
            return Batch(input_ids=torch.ones(1, 8, dtype=torch.long),
                         attention_mask=torch.ones(1, 8, dtype=torch.long))

    def load_encoder(*args, **kwargs):
        assert kwargs['dtype'] == torch.float32
        assert kwargs['local_files_only'] is True
        return Encoder()

    monkeypatch.setitem(sys.modules, 'transformers', SimpleNamespace(
        __version__=mb.TRANSFORMERS_VERSION,
        AutoModel=SimpleNamespace(from_pretrained=load_encoder),
        AutoTokenizer=SimpleNamespace(from_pretrained=lambda *a, **k: Tokenizer())))
    model = mb.ResearchModernBERT('synthetic', device='auto')
    result = model.predict('Synthetic incident')
    assert 0 <= result['yes_score'] <= 1
    assert result['runtime_device'] == 'cpu' and result['runtime_dtype'] == 'float32'
    assert result['research_only'] and not result['production_eligible']
    assert model.weights.head[1].weight.device.type == 'cpu'
