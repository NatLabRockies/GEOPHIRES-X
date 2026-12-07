"""Time an MC CLI process and its descendants. Requires psutil for measurement only."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('directory', type=Path)
    parser.add_argument('--cases', type=int, default=500)
    parser.add_argument('--workers', type=int, default=2)
    parser.add_argument('--blas', type=int, default=1)
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--uncached', action='store_true')
    parser.add_argument('--ensemble', choices=['price', 'mixed', 'geometry'], default='price')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    for run in range(args.repeat):
        directory = (args.directory / str(run)).resolve()
        directory.mkdir(parents=True, exist_ok=True)
        diag, report = directory / 'cases.json', directory / 'report.txt'
        settings = directory / 'settings.txt'
        draws = ['INPUT, Starting Heat Sale Price, uniform, 0.03, 0.09']
        if args.ensemble == 'mixed':
            draws.append('INPUT, Production Flow Rate per Well, uniform, 45, 65')
        elif args.ensemble == 'geometry':
            draws = ['INPUT, Junction Depth, uniform, 3250, 3700']
        settings.write_text(
            '\n'.join(
                [
                    *draws,
                    'SEED, 25993',
                    f'ITERATIONS, {args.cases}',
                    'OUTPUT, Project NPV',
                    'OUTPUT, Average Production Temperature',
                    f'MC_DIAGNOSTICS_FILE, {diag}',
                ]
            )
        )
        env = dict(
            os.environ,
            GEOPHIRES_MONTE_CARLO_MAX_WORKERS=str(args.workers),
            GEOPHIRES_MC_THERMAL_CACHE=str(int(not args.uncached)),
            CI='true',
            MPLBACKEND='Agg',
            OPENBLAS_NUM_THREADS=str(args.blas),
            MKL_NUM_THREADS=str(args.blas),
            VECLIB_MAXIMUM_THREADS=str(args.blas),
            OMP_NUM_THREADS=str(args.blas),
        )
        cmd = [
            sys.executable,
            '-m',
            'geophires_monte_carlo',
            str(root / 'src/geophires_x/GEOPHIRESv3.py'),
            str(root / 'benchmarks/rice_sbt.txt'),
            str(settings),
            str(report),
        ]
        peak = 0
        start = time.perf_counter()
        with (directory / 'run.log').open('w') as log, subprocess.Popen(  # noqa: S603
            cmd, cwd=directory, env=env, stdout=log, stderr=subprocess.STDOUT
        ) as proc:
            parent = psutil.Process(proc.pid)
            while proc.poll() is None:
                try:
                    processes = [parent, *parent.children(recursive=True)]
                    rss = sum(p.memory_info().rss for p in processes if p.is_running())
                    peak = max(peak, rss)
                except psutil.NoSuchProcess:
                    pass
                time.sleep(0.1)
            if proc.returncode:
                raise RuntimeError(f'Batch failed. See {directory / "run.log"}')
        elapsed = time.perf_counter() - start
        cases = json.loads(diag.read_text())['cases']
        valid = sum(c['valid'] for c in cases)
        rows = [row for row in report.read_text().splitlines() if ', (' in row]
        metrics = {
            'seconds': elapsed,
            'valid': valid,
            'valid_per_hour': 3600 * valid / elapsed,
            'peak_tree_rss_MiB': peak / 2**20,
            'solves': sum(c['thermal_solves'] for c in cases),
            'economic_evaluations': sum(c['economic_evaluations'] for c in cases),
            'case_rows_sha256': hashlib.sha256('\n'.join(rows).encode()).hexdigest(),
        }
        (directory / 'metrics.json').write_text(json.dumps(metrics, indent=2))
        print(json.dumps(metrics), flush=True)


if __name__ == '__main__':
    main()
