# ModernBERT-large research weights

Completed paired quick experiments, ranks 0 and 16, seeds 42–44. Best epochs selected on validation ROC-AUC; thresholds on validation F1*.

Research only; not a production worker artifact. No genuine intake/outcome validation. Base encoder and tokenizer must be obtained at the pinned Hugging Face revision in each manifest. Recreate the custom QVLoRA wrappers (layers 24–27 for rank 16), restore named adapter and head tensors, and apply the saved scaler. Standard PEFT loading is not supported. The export verifies tensor roundtrip, not end-to-end inference parity. No raw narratives, embedding caches, per-row scores or optimizer checkpoints included.
