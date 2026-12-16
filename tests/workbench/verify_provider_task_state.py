"""Check that local provider receipts reject credential-shaped metadata."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "dt-client-poster-mvp"))

from provider_task_state import OperationSpec, OperationStore


SYNTHETIC_CREDENTIALS = {
    "sk": "sk-synthetic-fixture",
    "akia": "AKIA" + "0" * 16,
    "jwt": "eyJfixture.segment",
}


def video_spec(model="wan2.7-t2v"):
    digest = "0" * 64
    return OperationSpec("task-1234567890", 1, digest, "video", "fixture-account",
                         model, digest, digest)


class OperationValidationTests(unittest.TestCase):
    def test_credential_shaped_model_ids_are_rejected(self):
        for shape, value in SYNTHETIC_CREDENTIALS.items():
            with self.subTest(shape=shape):
                with self.assertRaisesRegex(ValueError, "^invalid operation model$"):
                    video_spec(model=value)

    def test_invalid_job_ids_and_reason_codes_leave_receipts_unchanged(self):
        spec = video_spec()
        with TemporaryDirectory() as directory:
            store = OperationStore(directory)
            initial, created = store.start(spec)
            self.assertTrue(created)
            for shape, value in SYNTHETIC_CREDENTIALS.items():
                with self.subTest(shape=shape, field="reason_code"):
                    with self.assertRaisesRegex(ValueError, "^invalid operation reason code$"):
                        store.failed(spec, value.lower())
                    self.assertEqual(store.get(spec), initial)

        for shape, value in SYNTHETIC_CREDENTIALS.items():
            with self.subTest(shape=shape, field="job_id"), TemporaryDirectory() as directory:
                store = OperationStore(directory)
                initial, _ = store.start(spec)
                with self.assertRaisesRegex(ValueError, "^invalid operation job ID$"):
                    store.submitted(spec, value)
                self.assertEqual(store.get(spec), initial)

    def test_normal_identifiers_and_reason_round_trip(self):
        spec = video_spec()
        with TemporaryDirectory() as directory:
            store = OperationStore(directory)
            store.start(spec)
            job_id = "video-task-1234567890"
            store.submitted(spec, job_id)
            store.failed(spec, "video_failed", job_id=job_id)
            receipt = store.lookup(spec.task_id, spec.operation_id)
            self.assertEqual(receipt["job_id"], job_id)
            self.assertEqual(receipt["reason_code"], "video_failed")


if __name__ == "__main__":
    unittest.main()
