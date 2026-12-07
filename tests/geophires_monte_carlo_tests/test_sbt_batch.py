import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from threading import Condition
from types import SimpleNamespace
from unittest.mock import patch

from geophires_monte_carlo.MC_GeoPHIRES3 import main
from geophires_monte_carlo.thermal_cache import FIELDS
from geophires_monte_carlo.thermal_cache import calculate_cached
from geophires_monte_carlo.thermal_cache import thermal_key
from geophires_x.Model import Model


class BatchTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.root = Path(__file__).resolve().parents[2]
        self.deck = self.folder / 'input.txt'
        self.deck.write_text(
            (self.root / 'benchmarks/rice_sbt.txt').read_text()
            + '\nNumber of Multilateral Sections, 2\nPlant Lifetime, 1\n'
        )

    def test_distinct_keys_can_solve_concurrently_in_one_slot(self):
        condition = Condition()
        both_solving = Barrier(2)

        def calculate(key):
            reservoir = SimpleNamespace(**{field: SimpleNamespace(value=0) for field in FIELDS})
            reservoir.loop_hydraulics = [0], [0]
            reservoir.operating_profiles = None, None
            model = SimpleNamespace(reserv=reservoir)
            calculate_cached(model, key, self.folder, [condition], lambda: both_solving.wait(timeout=10))

        with ThreadPoolExecutor(max_workers=2) as workers:
            list(workers.map(calculate, ['a' * 64, 'b' * 64]))
        self.assertEqual([p.name for p in self.folder.glob('*.npz')], ['0.npz'])
        self.assertFalse(list(self.folder.glob('*.pending')))

    def batch(self, workers, cache=True, extra='', program=None):
        diag = self.folder / 'diagnostics.json'
        settings = self.folder / 'settings.txt'
        settings.write_text(
            f'INPUT, Starting Heat Sale Price, uniform, 0.03, 0.09\nOUTPUT, Project NPV\n'
            f'SEED, 249\nITERATIONS, 3\nMC_DIAGNOSTICS_FILE, {diag}\n{extra}'
        )
        report = self.folder / 'report.txt'
        with patch.dict(
            os.environ, GEOPHIRES_MONTE_CARLO_MAX_WORKERS=str(workers), GEOPHIRES_MC_THERMAL_CACHE=str(int(cache))
        ):
            main(
                [
                    str(program or self.root / 'src/geophires_x/GEOPHIRESv3.py'),
                    str(self.deck),
                    str(settings),
                    str(report),
                ]
            )
        return [line for line in report.read_text().splitlines() if ', (' in line], json.loads(diag.read_text())[
            'cases'
        ]

    def test_repeatable_rows_fresh_economics_and_shared_thermal_state(self):
        script = self.folder / 'GEOPHIRESv3.py'
        script.write_bytes((self.root / 'src/geophires_x/GEOPHIRESv3.py').read_bytes())
        rows, cases = self.batch(2, program=script)
        self.assertEqual(len(set(rows)), 3)
        self.assertEqual(sum(c['thermal_solves'] for c in cases), 1)
        self.assertEqual(sum(c['economic_evaluations'] for c in cases), 3)
        independent, cases = self.batch(1, cache=False)
        self.assertEqual(rows, independent)
        self.assertEqual(sum(c['thermal_solves'] for c in cases), 3)
        with self.deck.open('a') as f:
            f.write('Production Flow Rate per Well, = 20 + 200 * starting_heat_sale_price\n')
        _, cases = self.batch(2)
        self.assertEqual(sum(c['thermal_solves'] for c in cases), 3)

    def test_profile_contents_and_dispatch_dependencies(self):
        model = Model(False, self.deck)
        model.read_parameters()
        original = thermal_key(model, {'Flowrate File': 'digest1'})
        self.assertIsNotNone(original)
        self.assertNotEqual(original, thermal_key(model, {'Flowrate File': 'digest2'}))
        model.InputParameters['Operating Mode'] = object()
        self.assertIsNone(thermal_key(model, {}))

    def test_external_retry_preserves_case_draw(self):
        program = self.folder / 'GEOPHIRESv3.py'
        program.write_text(
            'from pathlib import Path\nimport sys\n'
            'draw = Path(sys.argv[1]).read_text().splitlines()[-1].split(",")[1].strip()\n'
            'marker = Path(__file__).parent / draw\n'
            'if not marker.exists():\n    marker.touch()\n    sys.exit(1)\n'
            'Path(sys.argv[2]).write_text(f"  Project NPV: {draw} MUSD\\n")\n'
        )
        rows, cases = self.batch(2, extra='RETRIES, 1\n', program=program)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(c['valid'] and len(c['errors']) == 1 for c in cases))
        independent, _ = self.batch(1, program=program)
        self.assertEqual(independent, rows)

    def test_failed_case_keeps_its_id_across_worker_counts(self):
        program = self.folder / 'missing.py'
        program.write_text(
            'from pathlib import Path\nimport sys\n'
            'price = float(Path(sys.argv[1]).read_text().splitlines()[-1].split(",")[1])\n'
            'value = price if price >= .06 else -9999.0\n'
            'Path(sys.argv[2]).write_text(f"  Project NPV: {value} MUSD\\n")\n'
        )
        rows, cases = self.batch(2, extra='RETRIES, 1\n', program=program)
        independent, single = self.batch(1, cache=False, extra='RETRIES, 1\n', program=program)
        self.assertEqual((independent, single), (rows, cases))
        self.assertEqual([(case['case_id'], case['valid']) for case in cases], [(0, True), (1, True), (2, False)])
        self.assertEqual(len(rows), 2)
        self.assertEqual(len(cases[2]['errors']), 2)
