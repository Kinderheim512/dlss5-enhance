import subprocess
import unittest

from dlss5_enhance import gpu


class Result:
    def __init__(self, returncode: int = 0, stdout: str = "", stderr: str = "") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def runner(nvidia=None, wmi=None):
    calls = []

    def run(command, timeout=0):
        calls.append(command)
        if command[0] == "nvidia-smi":
            if isinstance(nvidia, Exception):
                raise nvidia
            return nvidia if nvidia is not None else Result(1, "")
        if isinstance(wmi, Exception):
            raise wmi
        return wmi if wmi is not None else Result(0, "")

    run.calls = calls
    return run


class DetectTests(unittest.TestCase):
    def setUp(self):
        gpu.reset()

    def tearDown(self):
        gpu.reset()

    def test_nvidia_smi_wins(self):
        run = runner(nvidia=Result(0, "NVIDIA GeForce RTX 3070\n"))
        self.assertEqual(gpu.detect(run), gpu.NVIDIA)

    def test_wmi_names_the_vendor_when_nvidia_smi_is_absent(self):
        run = runner(nvidia=Result(1, ""), wmi=Result(0, "AMD Radeon RX 7900 XTX\n"))
        self.assertEqual(gpu.detect(run), gpu.AMD)

    def test_intel_is_recognised(self):
        run = runner(nvidia=FileNotFoundError(), wmi=Result(0, "Intel(R) UHD Graphics\n"))
        self.assertEqual(gpu.detect(run), gpu.INTEL)

    def test_an_unknown_adapter_stays_unknown(self):
        run = runner(nvidia=Result(1, ""), wmi=Result(0, "Microsoft Basic Display\n"))
        self.assertEqual(gpu.detect(run), gpu.UNKNOWN)

    def test_a_broken_wmi_falls_back_to_unknown(self):
        run = runner(nvidia=subprocess.TimeoutExpired("nvidia-smi", 1),
                     wmi=subprocess.TimeoutExpired("powershell", 1))
        self.assertEqual(gpu.detect(run), gpu.UNKNOWN)

    def test_the_answer_is_cached(self):
        run = runner(nvidia=Result(0, "NVIDIA GeForce RTX 3070\n"))
        gpu.detect(run)
        gpu.detect(run)
        self.assertEqual(len(run.calls), 1)

    def test_is_nvidia_reads_the_vendor(self):
        self.assertTrue(gpu.is_nvidia(gpu.NVIDIA))
        self.assertFalse(gpu.is_nvidia(gpu.AMD))


if __name__ == "__main__":
    unittest.main()
