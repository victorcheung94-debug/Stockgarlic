import os, tempfile, unittest
from unittest.mock import patch
from pathlib import Path
import monitor, worker
class TestWorker(unittest.TestCase):
    def test_interval(self):
        with patch.dict(os.environ,{'POLL_SECONDS':'5'}):self.assertEqual(worker.interval(),60)
        with patch.dict(os.environ,{'POLL_SECONDS':'foo'}):self.assertEqual(worker.interval(),120)
    def test_requires_persistence(self):
        with patch.dict(os.environ,{},clear=True),patch.object(monitor,'DRY_RUN',False):
            with self.assertRaises(RuntimeError):worker.configure_persistence()
    def test_persistent_directory(self):
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{'PERSISTENT_STATE_DIR':d,'SEED_FILE':d+'/missing'},clear=True),patch.object(monitor,'STATE',Path(d)/'initial.json'):
            worker.configure_persistence();self.assertEqual(monitor.STATE,Path(d)/'seen.json');self.assertEqual(monitor.STATE.read_text(),'{}')
    def test_cycle_failure(self):
        with patch.object(monitor,'main',side_effect=SystemExit('No sources')):self.assertFalse(worker.run_cycle())
        with patch.object(monitor,'main',return_value=None):self.assertTrue(worker.run_cycle())
if __name__=='__main__':unittest.main()
