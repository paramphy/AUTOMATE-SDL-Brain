"""Draw a phase diagram from the latest map model. Needs maps.enabled and at least one finished update.

    python phase_diagram.py
    python phase_diagram.py --x Cu_fraction --y time_min --fix temperature_C=450

Any two learned variables can be on the axes. The others are held fixed: at the middle of their range,
or at the value given with --fix. A diagram is only true for those fixed values, so report them with it.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from active_learning.cli import load_config  # noqa: E402
from active_learning.map_engine import MODEL_FILENAME  # noqa: E402
from active_learning.paths import resolve_workspace_paths  # noqa: E402
from active_learning.phase_gp import PhaseGP  # noqa: E402

COLOURS = ["#9ecae1", "#fdd49e", "#a1d99b", "#bcbddc", "#fc9272", "#ffe08a", "#c49c94", "#9edae5"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=ROOT / "config.yaml")
    parser.add_argument("--x"); parser.add_argument("--y")
    parser.add_argument("--fix", nargs="*", default=[], metavar="NAME=VALUE")
    parser.add_argument("--out", type=Path, help="PNG file (default: in the campaign's Brain folder)")
    args = parser.parse_args()

    config = args.config.expanduser().resolve()
    workspace = resolve_workspace_paths(config.parent, load_config(config))["workspace"]
    if not (workspace / MODEL_FILENAME).is_file():
        raise SystemExit("No map model yet. Run the worker with maps.enabled until it makes its first recommendations.")
    data = np.load(workspace / MODEL_FILENAME, allow_pickle=False)
    info, model = json.loads(str(data["info"])), PhaseGP.from_arrays(data)
    names = info["names"]
    if len(names) < 2:
        raise SystemExit("The model has only one variable; a diagram needs two.")
    x, y = args.x or names[0], args.y or next(n for n in names if n != (args.x or names[0]))
    if x not in names or y not in names or x == y:
        raise SystemExit(f"Choose two different variables from: {', '.join(names)}")

    def real(i: int, u: np.ndarray) -> np.ndarray:
        low, high = info["low"][i], info["high"][i]
        return low * (high / low) ** u if info["log"][i] else low + u * (high - low)

    def unit(i: int, value: float) -> float:
        low, high = info["low"][i], info["high"][i]
        return float(np.log(value / low) / np.log(high / low) if info["log"][i] else (value - low) / (high - low))

    fixed = {}
    for item in args.fix:
        name, _, value = item.partition("=")
        if name not in names or name in (x, y):
            raise SystemExit(f"--fix {item}: the name must be a learned variable that is not on an axis.")
        i = names.index(name); fixed[name] = float(value)
        if not info["low"][i] <= fixed[name] <= info["high"][i]:
            raise SystemExit(f"--fix {item}: outside the campaign's range {info['low'][i]:g} to {info['high'][i]:g}.")

    n, u = 141, np.linspace(0, 1, 141)
    points = np.full((n * n, len(names)), 0.5)
    for name, value in fixed.items():
        points[:, names.index(name)] = unit(names.index(name), value)
    points[:, names.index(x)], points[:, names.index(y)] = np.tile(u, n), np.repeat(u, n)
    chance = model.probability(points)
    region, sure = chance.argmax(1), chance.max(1)
    fade = np.clip((sure - 0.35) / 0.45, 0, 1)[:, None]

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgb

    rgb = np.array([to_rgb(c) for c in COLOURS])[region % len(COLOURS)] * fade + (1 - fade)
    figure, axis = plt.subplots(figsize=(7.2, 5.6))
    axis.pcolormesh(real(names.index(x), u), real(names.index(y), u), rgb.reshape(n, n, 3), shading="nearest", rasterized=True)
    others = [name for name in names if name not in (x, y)]
    if names[0] in (x, y) and not others:  # with more variables, films at other settings would mislead
        for film in info["films"]:
            span = [film["from"], film["to"]]
            axis.plot(*((span, [film[y]] * 2) if x == names[0] else ([film[x]] * 2, span)), color="#444444", lw=1.3)
    for i, setter in ((names.index(x), axis.set_xscale), (names.index(y), axis.set_yscale)):
        if info["log"][i]:
            setter("log")
    axis.set(xlabel=x, ylabel=y, xlim=real(names.index(x), u[[0, -1]]), ylim=real(names.index(y), u[[0, -1]]))
    held = ", ".join(f"{name} = {fixed.get(name, float(real(names.index(name), 0.5))):.4g}" for name in others)
    axis.set_title(f"{len(info['films'])} films" + (f". Held fixed: {held}" if held else ""), loc="left", fontsize=10)
    shown = sorted(set(region))
    handles = [plt.Rectangle((0, 0), 1, 1, fc=COLOURS[k % len(COLOURS)], ec="grey") for k in shown]
    labels = [f"Group {k + 1}" for k in shown]
    handles.append(plt.Rectangle((0, 0), 1, 1, fc="white", ec="grey")); labels.append("Pale: unsure")
    if axis.lines:
        handles.append(axis.lines[0]); labels.append("One film")
    figure.legend(handles, labels, loc="lower center", ncols=5, frameon=False, fontsize=9)
    figure.tight_layout(rect=(0, 0.1, 1, 1))
    out = args.out or workspace / f"phase_diagram_{x}_{y}.png".replace("/", "-")
    figure.savefig(out, dpi=180)
    print("Saved", out)


if __name__ == "__main__":
    main()
