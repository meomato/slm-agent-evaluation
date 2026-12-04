"""Offline regression checks for model routing and measurement preflight."""
import copy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_pilot as launcher


class ModelSelectionTests(unittest.TestCase):
    def setUp(self):
        self.catalog = launcher.read_model_catalog()
        self.limits = {"context_length": 8192, "parallel_predictions": 1}

    def inventory(self, model_id):
        return {"models": [{
            "key": model_id, "type": "llm", "publisher": "unsloth",
            "architecture": "qwen35", "quantization": {"name": "Q4_K_M"},
            "loaded_instances": [{"id": model_id, "config": {"context_length": 8192, "parallel": 1}}],
            "capabilities": {"trained_for_tool_use": True, "reasoning": {"allowed_options": ["off", "on"]}},
        }]}

    def test_selected_model_reaches_real_cli_arguments(self):
        for model_id in self.catalog["models"]:
            with self.subTest(model=model_id):
                selected, entry = launcher.select_model({"model_id": "qwen3.5-2b"}, self.catalog, model_id)
                command = launcher.build_chat_command(["hermes", "-p", "eval"], selected, Path("fixture"), Path("prompt.txt"), 6)
                self.assertEqual(command[command.index("--model") + 1], model_id)
                self.assertEqual(command[command.index("--reasoning") + 1], "none")
                self.assertEqual(command[command.index("--toolsets") + 1], "file")
                self.assertEqual(entry["checkpoint"].lower(), "qwen/" + model_id)
                self.assertNotIn("qwen3-4b-instruct-2507", command)

    def test_local_default_and_unknown_model(self):
        self.assertEqual(launcher.select_model({}, self.catalog)[0], "qwen3.5-2b")
        with self.assertRaises(ValueError):
            launcher.select_model({}, self.catalog, "qwen3-4b-instruct-2507")

    def test_acknowledgement_is_per_model(self):
        generation = {"profile_id": "slm-qwen35-dev-v1"}
        local = {"server_generation_profile": generation["profile_id"],
                 "server_generation_profiles": {"qwen3.5-2b": generation["profile_id"]}}
        self.assertTrue(launcher.sampling_acknowledged(local, "qwen3.5-2b", generation))
        self.assertFalse(launcher.sampling_acknowledged(local, "qwen3.5-4b", generation))

    def test_both_model_preflights_accept_matching_instances(self):
        for model_id, model in self.catalog["models"].items():
            inventory = self.inventory(model_id)
            before = copy.deepcopy(inventory)
            _, instance = launcher.require_model_instance(inventory, model_id, model, self.limits)
            self.assertEqual(instance["id"], model_id)
            self.assertEqual(inventory, before)

    def test_preflight_rejects_configuration_and_capability_mismatches(self):
        model_id = "qwen3.5-2b"
        model = self.catalog["models"][model_id]
        for field, value in (("context_length", 4096), ("parallel", 4)):
            with self.subTest(field=field):
                inventory = self.inventory(model_id)
                inventory["models"][0]["loaded_instances"][0]["config"][field] = value
                with self.assertRaises(RuntimeError):
                    launcher.require_model_instance(inventory, model_id, model, self.limits)
        for field, value in (("publisher", "other"), ("architecture", "other"),
                             ("quantization", {"name": "Q8_0"}), ("loaded_instances", []),
                             ("capabilities", {"trained_for_tool_use": False})):
            with self.subTest(field=field):
                inventory = self.inventory(model_id)
                inventory["models"][0][field] = value
                with self.assertRaises(RuntimeError):
                    launcher.require_model_instance(inventory, model_id, model, self.limits)

    def test_other_loaded_llm_is_rejected_without_unloading_it(self):
        inventory = self.inventory("qwen3.5-2b")
        inventory["models"] += self.inventory("qwen3.5-4b")["models"]
        before = copy.deepcopy(inventory)
        with self.assertRaises(RuntimeError):
            launcher.require_model_instance(inventory, "qwen3.5-2b",
                                            self.catalog["models"]["qwen3.5-2b"], self.limits)
        self.assertEqual(inventory, before)

    def test_same_size_model_file_corruption_is_detected(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "model.gguf"
            path.write_bytes(b"onetwo")
            model = {"gguf_relative_path": "model.gguf", "gguf_size_bytes": 6,
                     "gguf_sha256": hashlib.sha256(b"onetwo").hexdigest()}
            local = {"models_dir": temporary}
            self.assertEqual(launcher.verify_model_file(local, model)["sha256"], model["gguf_sha256"])
            path.write_bytes(b"twotwo")
            with self.assertRaises(RuntimeError):
                launcher.verify_model_file(local, model)


class ModelSwitchingTests(unittest.TestCase):
    """The management API is replaced with mocks; no local server is contacted."""

    setUp = ModelSelectionTests.setUp
    inventory = ModelSelectionTests.inventory

    def prepare(self, before, after=None, responses=None):
        from unittest.mock import patch
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.log_path = Path(self.temp.name) / "preparation.json"
        inventory_responses = [before] if after is None else [before, after]
        self.read_patch = patch.object(launcher, "read_model_inventory", side_effect=inventory_responses)
        self.action_patch = patch.object(launcher, "post_model_action", side_effect=responses)
        self.read_api = self.read_patch.start()
        self.action_api = self.action_patch.start()
        self.addCleanup(self.read_patch.stop)
        self.addCleanup(self.action_patch.stop)
        return lambda: launcher.prepare_model_server(
            "http://localhost:1235/v1", "qwen3.5-2b", self.catalog["models"]["qwen3.5-2b"],
            self.limits, set(self.catalog["models"]) | {"qwen3-4b-instruct-2507"}, self.log_path)

    def test_switch_unloads_project_model_and_loads_selected(self):
        before = self.inventory("qwen3.5-2b")
        before["models"][0]["loaded_instances"] = []
        before["models"] += self.inventory("qwen3.5-4b")["models"]
        run = self.prepare(before, self.inventory("qwen3.5-2b"), [
            {"instance_id": "qwen3.5-4b"},
            {"status": "loaded", "instance_id": "qwen3.5-2b", "load_time_seconds": 2.5},
        ])
        report, _ = run()
        self.assertTrue(report["success"])
        self.assertFalse(report["reused_loaded_instance"])
        self.assertEqual(report["load_time_seconds"], 2.5)
        self.assertEqual([call.args[1] for call in self.action_api.call_args_list], ["unload", "load"])
        self.assertEqual(self.action_api.call_args_list[-1].args[2]["model"], "qwen3.5-2b")

    def test_matching_model_is_reused_without_load_or_unload(self):
        run = self.prepare(self.inventory("qwen3.5-2b"), self.inventory("qwen3.5-2b"))
        report, _ = run()
        self.assertTrue(report["reused_loaded_instance"])
        self.assertEqual(report["load_time_seconds"], 0.0)
        self.action_api.assert_not_called()

    def test_unknown_loaded_model_blocks_before_mutation(self):
        before = self.inventory("qwen3.5-2b")
        before["models"] += self.inventory("unrelated-model")["models"]
        run = self.prepare(before)
        with self.assertRaises(RuntimeError):
            run()
        self.action_api.assert_not_called()
        import json
        report = json.loads(self.log_path.read_text(encoding="utf-8"))
        self.assertEqual(report["failure_stage"], "model_preparation")
        self.assertFalse(report["success"])

    def test_wrong_context_reloads_selected_model(self):
        before = self.inventory("qwen3.5-2b")
        before["models"][0]["loaded_instances"][0]["config"]["context_length"] = 4096
        run = self.prepare(before, self.inventory("qwen3.5-2b"), [
            {"instance_id": "qwen3.5-2b"},
            {"status": "loaded", "instance_id": "qwen3.5-2b", "load_time_seconds": 1.0},
        ])
        report, _ = run()
        self.assertFalse(report["reused_loaded_instance"])
        self.assertEqual(self.action_api.call_args_list[-1].args[2]["context_length"], 8192)

    def test_load_failure_preserves_infrastructure_log(self):
        before = self.inventory("qwen3.5-2b")
        before["models"][0]["loaded_instances"] = []
        run = self.prepare(before, responses=RuntimeError("Synthetic OOM"))
        with self.assertRaisesRegex(RuntimeError, "Model preparation failed"):
            run()
        import json
        report = json.loads(self.log_path.read_text(encoding="utf-8"))
        self.assertIn("Synthetic OOM", report["error"])
        self.assertEqual(report["actions"][0]["operation"], "load")

    def test_failed_capability_check_prevents_unload(self):
        before = self.inventory("qwen3.5-2b")
        before["models"][0]["capabilities"]["trained_for_tool_use"] = False
        run = self.prepare(before)
        with self.assertRaises(RuntimeError):
            run()
        self.action_api.assert_not_called()

    def test_os_lock_prevents_overlap_and_releases(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "runtime.lock"
            with launcher.model_runtime_lock(path):
                with self.assertRaisesRegex(RuntimeError, "Another project run"):
                    with launcher.model_runtime_lock(path):
                        self.fail("Overlapping runtime ownership was accepted")
            with launcher.model_runtime_lock(path):
                pass

    def test_management_helper_refuses_generation_endpoint(self):
        from runtime_capture import post_model_action
        with self.assertRaises(ValueError):
            post_model_action("http://localhost:1235/v1", "chat/completions", {})


if __name__ == "__main__":
    unittest.main()
