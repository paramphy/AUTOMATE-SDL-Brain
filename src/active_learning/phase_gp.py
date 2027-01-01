"""Gaussian-process classifier for phase regions, with a Matern 5/2 kernel."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import torch


class PhaseGP:
    """Sparse variational GP: one hidden surface per region; the highest surface wins (softmax)."""

    def __init__(self, n_groups: int, n_reference: int = 250, seed: int = 0):
        self.C, self.M, self.seed = n_groups, n_reference, seed

    @staticmethod
    def _kernel(a: torch.Tensor, b: torch.Tensor, lengths: torch.Tensor, amplitude: torch.Tensor) -> torch.Tensor:
        r2 = ((a[:, None] - b[None]) / lengths).pow(2).sum(-1)
        r = torch.sqrt(r2 + 1e-12)
        return amplitude ** 2 * (1 + 5 ** 0.5 * r + 5 / 3 * r2) * torch.exp(-(5 ** 0.5) * r)

    def _factor(self) -> torch.Tensor:
        return torch.tril(self.R, -1) + torch.diag_embed(torch.diagonal(self.R, dim1=1, dim2=2).exp())

    def _latent(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        lengths, amplitude = self.h[:-1].exp(), self.h[-1].exp()
        k = self._kernel(self.Z, self.Z, lengths, amplitude)
        chol = torch.linalg.cholesky(k + 1e-6 * amplitude ** 2 * torch.eye(len(self.Z), dtype=k.dtype))
        a = torch.linalg.solve_triangular(chol, self._kernel(self.Z, x, lengths, amplitude), upper=False)
        variance = amplitude ** 2 - (a ** 2).sum(0) + (self._factor().transpose(1, 2) @ a).pow(2).sum(1)
        return a.T @ self.m, variance.T.clamp_min(1e-9)

    def fit(self, x: np.ndarray, y: np.ndarray, n_effective: float, steps: int = 300, batch: int = 800) -> "PhaseGP":
        """x: rows on 0..1 scales, composition first. n_effective: how many independent points they are worth."""
        from sklearn.cluster import KMeans

        x = np.asarray(x, float)
        some = x[np.random.default_rng(self.seed).choice(len(x), min(4000, len(x)), replace=False)]
        m = min(self.M, len(np.unique(some, axis=0)))
        dtype = torch.double
        self.Z = torch.tensor(KMeans(m, n_init=1, max_iter=15, random_state=self.seed).fit(some).cluster_centers_, dtype=dtype)
        start = torch.tensor(np.log([0.25] + [0.9] * (x.shape[1] - 1) + [3.0]), dtype=dtype)
        self.h = start.clone().requires_grad_(True)
        self.m = torch.zeros(m, self.C, dtype=dtype, requires_grad=True)
        self.R = torch.zeros(self.C, m, m, dtype=dtype, requires_grad=True)
        tx, ty = torch.tensor(x, dtype=dtype), torch.tensor(np.asarray(y), dtype=torch.long)
        generator = torch.Generator().manual_seed(self.seed)
        optimizer = torch.optim.Adam([self.h, self.m, self.R], lr=0.05)
        for _ in range(steps):
            i = torch.randint(len(tx), (min(batch, len(tx)),), generator=generator)
            mean, variance = self._latent(tx[i])
            f = mean + variance.sqrt() * torch.randn((6, *mean.shape), generator=generator, dtype=dtype)
            likelihood = torch.log_softmax(f, -1)[:, torch.arange(len(i)), ty[i]].mean()
            divergence = (0.5 * ((self._factor() ** 2).sum() + (self.m ** 2).sum() - self.m.numel())
                          - torch.diagonal(self.R, dim1=1, dim2=2).sum())
            loss = -n_effective * likelihood + divergence + ((self.h - start) ** 2).sum()
            optimizer.zero_grad(); loss.backward(); optimizer.step()
        self.h, self.m, self.R = self.h.detach(), self.m.detach(), self.R.detach()
        return self

    def _draws(self, x: np.ndarray, n: int = 48) -> torch.Tensor:
        e = torch.randn((n, 1, self.C), generator=torch.Generator().manual_seed(1), dtype=torch.double)
        parts = []
        with torch.no_grad():
            for part in torch.tensor(np.asarray(x, float), dtype=torch.double).split(4000):
                mean, variance = self._latent(part)
                parts.append(torch.softmax(mean + variance.sqrt() * e, -1))
        return torch.cat(parts, 1)

    def probability(self, x: np.ndarray) -> np.ndarray:
        return self._draws(x).mean(0).numpy()

    def information(self, x: np.ndarray) -> np.ndarray:
        """BALD, in nats: how much a label at x would teach the model. Low at a boundary already known well."""
        def entropy(p: torch.Tensor) -> torch.Tensor:
            return -(p * p.clamp_min(1e-12).log()).sum(-1)
        p = self._draws(x)
        return (entropy(p.mean(0)) - entropy(p).mean(0)).clamp_min(0).numpy()

    @property
    def lengths(self) -> np.ndarray:
        return self.h[:-1].exp().numpy()

    def arrays(self) -> dict[str, np.ndarray]:
        return {"Z": self.Z.numpy(), "h": self.h.numpy(), "m": self.m.numpy(), "R": self.R.numpy()}

    @classmethod
    def from_arrays(cls, data) -> "PhaseGP":
        model = cls(int(data["m"].shape[1]))
        for name in ("Z", "h", "m", "R"):
            setattr(model, name, torch.tensor(np.asarray(data[name]), dtype=torch.double))
        return model
