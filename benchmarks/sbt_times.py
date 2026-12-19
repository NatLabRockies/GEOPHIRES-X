"""Measure fresh CLI processes separately from in-process reservoir calculations."""

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from geophires_x.Model import Model


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('inputs', nargs='+', type=Path)
    parser.add_argument('--repeat', type=int, default=3)
    args = parser.parse_args()
    for path in args.inputs:
        path = path.resolve()
        cold, warm = [], []
        with tempfile.TemporaryDirectory() as directory:
            for _ in range(args.repeat):
                start = time.perf_counter()
                subprocess.run(  # noqa: S603
                    [sys.executable, '-m', 'geophires_x', str(path), str(Path(directory) / 'case.out')],
                    check=True,
                    stdout=subprocess.DEVNULL,
                )
                cold.append(time.perf_counter() - start)
                model = Model(False, path)
                model.read_parameters()
                start = time.perf_counter()
                model.reserv.Calculate(model)
                warm.append(time.perf_counter() - start)
        print(json.dumps({'case': path.name, 'cold': cold, 'warm': warm}), flush=True)


if __name__ == '__main__':
    main()
