import multiprocessing
import sys
import time
import unittest
from pathlib import Path

from geophires_x_client import GeophiresXClient
from geophires_x_client import GeophiresXResult
from geophires_x_client.geophires_input_parameters import EndUseOption
from geophires_x_client.geophires_input_parameters import ImmutableGeophiresInputParameters


def run_client_in_process(client, params_dict, result_queue):
    params = ImmutableGeophiresInputParameters(params_dict)
    result = client.get_geophires_result(params)
    # Each input instance has a unique output path. Only a cache miss writes that path.
    result_queue.put((result, params.get_output_file_path()))


class MultiprocessingSafetyTestCase(unittest.TestCase):
    def test_client_runs_real_geophires_and_caches_across_processes(self):
        params = {
            'Print Output to Console': 0,
            'End-Use Option': EndUseOption.DIRECT_USE_HEAT.value,
            'Reservoir Model': 1,
            'Time steps per year': 1,
            'Reservoir Depth': 4 + time.time_ns() / 1e19,
            'Gradient 1': 50,
            'Maximum Temperature': 550,
        }
        if GeophiresXClient._manager is None:
            self.addCleanup(GeophiresXClient.shutdown)
        client = GeophiresXClient(enable_caching=True)
        ctx = multiprocessing.get_context('spawn' if sys.platform == 'win32' else 'fork')
        result_queue = ctx.Queue()
        workers = []
        try:
            for _ in range(4):
                worker = ctx.Process(target=run_client_in_process, args=(client, params, result_queue))
                worker.start()
                workers.append(worker)

            results = [result_queue.get(timeout=120) for _ in workers]
            for worker in workers:
                worker.join(timeout=30)
                self.assertEqual(worker.exitcode, 0)
        finally:
            for worker in workers:
                if worker.is_alive():
                    worker.terminate()
                worker.join()
                worker.close()
            result_queue.close()

        output_paths = set()
        simulations = 0
        for result, requested_path in results:
            self.assertIsInstance(result, GeophiresXResult)
            self.assertIsInstance(result.direct_use_heat_breakeven_price_USD_per_MMBTU, float)
            output_path = Path(result.output_file_path)
            output_paths.add(output_path)
            if output_path == requested_path:
                simulations += 1

        self.assertEqual(simulations, 1)
        self.assertEqual(len(output_paths), 1)


if __name__ == '__main__':
    unittest.main()
