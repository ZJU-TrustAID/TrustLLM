"""The real training paths apply short final accumulation groups on CPU."""

from types import SimpleNamespace
import unittest

from datamark.real.lm import TrainableLM


class FinalGradientAccumulationTest(unittest.TestCase):
    def setUp(self):
        try:
            import torch
        except ImportError:
            self.skipTest("CPU PyTorch is unavailable")
        self.torch = torch

    def run_training(self, mode, sample_count, epochs, accumulation):
        torch = self.torch

        class ConstantGradientModel(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.weight = torch.nn.Parameter(torch.zeros(()))

            def forward(self, input_ids, labels):
                return SimpleNamespace(loss=0.25 * self.weight + 2.0)

        lm = TrainableLM.__new__(TrainableLM)
        lm.torch = torch
        lm.model = ConstantGradientModel()
        lm.device = "cpu"
        lm.tokenizer = SimpleNamespace(pad_token_id=0)
        lm.encode = lambda text: [1] * len(text)
        lm._make_optimizer = lambda params, lr, ignored: torch.optim.SGD(params, lr=lr)
        data = ["abcd"] * sample_count if mode == "train" else [("ab", "cd")] * sample_count
        stats = getattr(lm, mode)(data, epochs=epochs, batch_size=1, grad_accum=accumulation, lr=1.0)
        return lm.model.weight.item(), stats

    def test_final_group_takes_full_step_after_two_complete_groups(self):
        for mode in ("train", "train_completion"):
            with self.subTest(mode=mode):
                weight, stats = self.run_training(mode, sample_count=5, epochs=1, accumulation=2)
                self.assertAlmostEqual(weight, -0.75)
                self.assertEqual(stats["steps"], 5)
                self.assertAlmostEqual(stats["final_loss"], (2 - 0.25 * 0.5) / 2)

    def test_one_group_spanning_epochs_still_takes_an_update(self):
        for mode in ("train", "train_completion"):
            with self.subTest(mode=mode):
                weight, stats = self.run_training(mode, sample_count=1, epochs=2, accumulation=7)
                self.assertAlmostEqual(weight, -0.25)
                self.assertEqual(stats["steps"], 2)
