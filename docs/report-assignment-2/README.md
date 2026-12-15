# CyberGuard — Predictive and Prescriptive Maintenance

[Read the English team report (PDF)](CyberGuard-Predictive-Prescriptive-Maintenance.pdf)
or open the [LaTeX source](main.tex). This companion to the
[first technical report](../report/) covers Assignment 2 at `b57e89e`.

The [VCDB preparation notes](../vcdb-data.md) describe the two archive
figures. Their aggregate counts are embedded in TikZ, so rebuilding does
not require the dataset. The appendix uses the original
[BPMN diagram](../bpmn/Predikcia.png) in two overlapping views.

The [baseline study](../disclosure-ai-implementation.md), [ModernBERT
evaluation](../disclosure-modernbert-handoff.md) and [expert rules](../prescriptive-measures.md)
document the integrated work. The matched BGE-M3 and weighting comparisons
also draw on the team's local experiment handoff at `59863a6`, outside
`main`. The [demo guide](../disclosure-modernbert-demo.md) describes the
experimental prediction path. Controlled rule examples are separate from
the browser demonstration.

## Rebuild

From the repository root with Tectonic (tested with 0.17.0):

```sh
out=$(mktemp -d)
tectonic --outdir "$out" docs/report-assignment-2/main.tex
cp "$out/main.pdf" docs/report-assignment-2/CyberGuard-Predictive-Prescriptive-Maintenance.pdf
```

The first build may download TeX resources. Check the contents, chart labels
and landscape appendix after changing the source.
