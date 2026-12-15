"""Offline synthetic tests of measurements, provenance and bounded state."""

import json
import math
import unittest

from activation import ActivationModel, LABELS, LEXICAL_REPRESENTATION, activate, encode
from introspection import Introspector
from trace_store import TraceStore


CONVERSATION_A = "11111111-1111-4111-8111-111111111111"
CONVERSATION_B = "22222222-2222-4222-8222-222222222222"
OBSERVATION = "33333333-3333-4333-8333-333333333333"
FACULTIES = (
    "verify_evidence", "retrieve_context", "review_plan", "check_permissions", "seek_clarification"
)
REPRESENTATION = "kin.introspection.signals/0.1"


class CountingModel(ActivationModel):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.inspect_calls = 0

    def inspect_features(self, features, *, internals=False):
        self.inspect_calls += 1
        return super().inspect_features(features, internals=internals)


class ModelTests(unittest.TestCase):
    def test_measured_scores_and_internals_are_actual_forward_outputs(self):
        model = ActivationModel()
        measured = model.inspect("synthetic engineering example", internals=True)
        self.assertEqual(measured["scores"], model.predict("synthetic engineering example"))
        self.assertEqual(len(measured["hidden"]), 16)
        self.assertEqual(len(measured["logits"]), 5)
        self.assertTrue(all(-1 <= value <= 1 for value in measured["hidden"]))
        for logit, score in zip(measured["logits"], measured["scores"]):
            self.assertAlmostEqual(1.0 / (1.0 + math.exp(-logit)), score)
        self.assertEqual(measured["modelDigest"], model.status()["modelDigest"])
        self.assertEqual(model.status()["parameterCount"], 2149)
        self.assertEqual(model.status()["executionDevice"], "cpu")
        self.assertNotIn("hidden", model.inspect("synthetic engineering example"))

    def test_weight_identity_is_deterministic_and_changes_with_training(self):
        model = ActivationModel()
        initial = model.status()
        self.assertEqual(initial["modelDigest"], ActivationModel().status()["modelDigest"])
        self.assertNotEqual(initial["modelDigest"], ActivationModel(43).status()["modelDigest"])
        model.train("code software tests", ["engineering"])
        trained = model.status()
        self.assertNotEqual(trained["modelDigest"], initial["modelDigest"])
        self.assertEqual(trained["trainingSteps"], 1)

    def test_numeric_representation_and_labels_are_part_of_model_identity(self):
        model = ActivationModel(input_dim=48, labels=FACULTIES, representation_id=REPRESENTATION)
        observation = model.inspect_features([0.0] * 48, internals=True)
        self.assertEqual(model.status()["parameterCount"], 869)
        self.assertEqual(model.labels, FACULTIES)
        self.assertEqual(observation["representation"], REPRESENTATION)
        renamed = ActivationModel(input_dim=48, labels=tuple(reversed(FACULTIES)), representation_id=REPRESENTATION)
        versioned = ActivationModel(input_dim=48, labels=FACULTIES, representation_id="kin.introspection.signals/0.2")
        self.assertNotEqual(observation["modelDigest"], renamed.status()["modelDigest"])
        self.assertNotEqual(observation["modelDigest"], versioned.status()["modelDigest"])
        model.train_features([1.0] + [0.0] * 47, ["verify_evidence"])
        self.assertEqual(model.status()["trainingSteps"], 1)
        with self.assertRaises(ValueError):
            model.predict("text is not accepted by numeric model")
        with self.assertRaises(AttributeError):
            model.labels = ("changed",)

    def test_numeric_arrays_are_validated_before_training_mutation(self):
        model = ActivationModel(input_dim=4, labels=("review",), representation_id="test.numeric/0.1")
        original = model.status()
        for vector in ([0.0] * 3, [0.0, 0.0, 0.0, float("nan")], [True, 0, 0, 0], [2, 0, 0, 0], [10**1000, 0, 0, 0]):
            with self.subTest(vector=vector), self.assertRaises(ValueError):
                model.train_features(vector, ["review"])
        self.assertEqual(model.status(), original)

    def test_observations_are_detached_and_do_not_change_training(self):
        observed, control = ActivationModel(), ActivationModel()
        receipt = observed.inspect("code software tests", internals=True)
        receipt["scores"][0] = 99
        receipt["hidden"][0] = 99
        receipt["logits"][0] = 99
        self.assertEqual(observed.predict("code software tests"), control.predict("code software tests"))
        observed.train("security audit", ["security"])
        control.train("security audit", ["security"])
        self.assertEqual(observed.status(), control.status())

    def test_original_synthetic_training_fit_is_preserved(self):
        # Training-set fit only; this test makes no generalization claim.
        data = [
            ("code software tests", ["engineering"]),
            ("security audit credentials", ["security"]),
            ("constitution policy governance", ["governance"]),
            ("paint models miniatures", ["miniatures"]),
            ("recall memory continuity", ["memory"]),
            ("code tests security audit", ["engineering", "security"]),
        ]
        model = ActivationModel()
        for _ in range(400):
            for text, targets in data:
                model.train(text, targets)
        for text, targets in data:
            self.assertEqual(activate(model.predict(text)), targets)

    def test_invalid_initialization_and_local_text_do_not_change_state(self):
        for seed in (-1, True, 2**32, float("nan")):
            with self.subTest(seed=seed), self.assertRaises(ValueError):
                ActivationModel(seed)
        model = ActivationModel()
        original = model.status()
        for value in (None, ["code"], "x" * 65537, "\ud800"):
            with self.subTest(value_type=type(value)), self.assertRaises(ValueError):
                model.inspect(value)
        for targets, lr in ((["unknown"], 0.1), (["engineering", "engineering"], 0.1), (["engineering"], 0), (["engineering"], True)):
            with self.subTest(targets=targets, lr=lr), self.assertRaises(ValueError):
                model.train("code", targets, lr)
        self.assertEqual(model.status(), original)
        self.assertEqual(len(encode("")), 128)

    def test_hysteresis_and_threshold_validation(self):
        self.assertEqual(activate([0.5, 0, 0, 0, 0], ["engineering"]), ["engineering"])
        self.assertEqual(activate([0.5, 0, 0, 0, 0]), [])
        for scores, previous, enter, exit in (
            ([float("nan"), 0, 0, 0, 0], [], 0.65, 0.4),
            ([True, 0, 0, 0, 0], [], 0.65, 0.4),
            ([0] * 5, ["unknown"], 0.65, 0.4),
            ([0] * 5, [], 0.4, 0.65),
        ):
            with self.subTest(scores=scores, previous=previous), self.assertRaises(ValueError):
                activate(scores, previous, enter, exit)


class IntrospectorTests(unittest.TestCase):
    def setUp(self):
        self.store = TraceStore()
        self.addCleanup(self.store.close)

    def test_one_model_pass_and_one_receipt_per_evaluation(self):
        model = CountingModel()
        introspector = Introspector(model, self.store, internals=True)
        result = introspector.evaluate("synthetic local sample", CONVERSATION_A)
        self.assertEqual(model.inspect_calls, 1)
        events = self.store.snapshot()
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event["id"], result["traceId"])
        self.assertEqual(event["kind"], "activation.evaluated")
        self.assertEqual(event["data"]["evidence"], "measured")
        self.assertEqual(event["data"]["source"], "model-forward-pass")
        self.assertEqual(event["data"]["scores"], model.predict("synthetic local sample"))
        self.assertEqual(event["data"]["modelDigest"], model.status()["modelDigest"])
        self.assertEqual(len(event["data"]["hidden"]), 16)
        self.assertGreaterEqual(event["data"]["durationMs"], 0)
        self.assertNotIn("synthetic local sample", json.dumps(event))

    def test_numeric_entry_point_uses_actual_model_and_separate_input_provenance(self):
        model = CountingModel(input_dim=48, labels=FACULTIES, representation_id=REPRESENTATION)
        introspector = Introspector(model, self.store)
        features = [1.0] + [0.0] * 47
        metadata = {
            "representation": REPRESENTATION,
            "packetBytes": 700,
            "measuredCount": 1,
            "reportedCount": 0,
            "unknownCount": 15,
            "trigger": "tool-result",
            "sequence": 1,
            "observationId": OBSERVATION,
            "dataClass": "private-derived",
        }
        result = introspector.evaluate_features(features, CONVERSATION_A, metadata)
        self.assertEqual(model.inspect_calls, 1)
        event = self.store.snapshot()[0]
        self.assertEqual(result["scores"], model.predict_features(features))
        self.assertEqual(event["data"]["labels"], list(FACULTIES))
        self.assertEqual(event["data"]["inputTelemetry"], metadata)
        self.assertEqual(event["data"]["inputTelemetryEvidence"], "caller-supplied")
        self.assertNotIn("features", event["data"])
        metadata["packetBytes"] = 123
        self.assertEqual(self.store.snapshot()[0]["data"]["inputTelemetry"]["packetBytes"], 700)

    def test_numeric_metadata_is_allowlisted_before_any_pass(self):
        model = CountingModel(input_dim=48, labels=FACULTIES, representation_id=REPRESENTATION)
        introspector = Introspector(model, self.store)
        for metadata in (
            {"text": "private text"},
            {"representation": LEXICAL_REPRESENTATION},
            {"packetBytes": -1},
            {"sequence": True},
            {"trigger": "unrestricted explanation of a private conversation"},
            {"observationId": "personal-name"},
        ):
            with self.subTest(metadata=metadata), self.assertRaises(ValueError):
                introspector.evaluate_features([0.0] * 48, CONVERSATION_A, metadata)
        self.assertEqual(model.inspect_calls, 0)
        self.assertEqual(self.store.snapshot(), [])

    def test_conversation_states_are_isolated_and_chained(self):
        introspector = Introspector(ActivationModel(), self.store, enter=0.45, exit=0.2)
        first = introspector.evaluate("synthetic", CONVERSATION_A)
        self.assertTrue(first["active"])
        introspector.evaluate("synthetic", CONVERSATION_B)
        introspector.evaluate("synthetic", CONVERSATION_A)
        events = self.store.snapshot()
        self.assertEqual(events[1]["data"]["previous"], [])
        self.assertIsNone(events[1]["parentId"])
        self.assertEqual(events[2]["data"]["previous"], first["active"])
        self.assertEqual(events[2]["parentId"], first["traceId"])
        self.assertEqual(events[2]["data"]["stateOrigin"], "continued")
        first["active"].clear()
        introspector.evaluate("synthetic", CONVERSATION_A)
        self.assertTrue(self.store.snapshot()[-1]["data"]["previous"])

    def test_capacity_requires_explicit_observed_reset(self):
        model = CountingModel()
        introspector = Introspector(model, self.store, max_conversations=1)
        first = introspector.evaluate("synthetic", CONVERSATION_A)
        with self.assertRaisesRegex(ValueError, "explicitly reset"):
            introspector.evaluate("synthetic", CONVERSATION_B)
        self.assertEqual(model.inspect_calls, 1)
        reset = introspector.reset(CONVERSATION_A)
        self.assertTrue(reset["reset"])
        event = self.store.snapshot()[-1]
        self.assertEqual(event["kind"], "state.reset")
        self.assertEqual(event["parentId"], first["traceId"])
        self.assertEqual(event["data"]["active"], [])
        introspector.evaluate("synthetic", CONVERSATION_B)
        self.assertEqual(introspector.status()["conversationCount"], 1)
        self.assertFalse(introspector.status()["temporalDecay"])

    def test_reports_are_attributed_not_misrepresented_as_measured_execution(self):
        model = ActivationModel()
        introspector = Introspector(model, self.store)
        first = introspector.evaluate("synthetic", CONVERSATION_A)
        identity = model.status()
        executed = introspector.report_execution(first["traceId"], capability="review.security", status="completed")
        outcome = introspector.report_outcome(first["traceId"], rating="useful", source="user")
        self.assertEqual(executed["data"]["evidence"], "reported")
        self.assertEqual(executed["data"]["source"], "caller")
        self.assertEqual(outcome["data"]["evidence"], "reported")
        self.assertEqual(outcome["data"]["source"], "user")
        self.assertEqual(outcome["parentId"], first["traceId"])
        self.assertEqual(outcome["conversationId"], CONVERSATION_A)
        self.assertEqual(model.status(), identity)
        self.assertFalse(introspector.status()["automaticTraining"])
        self.assertFalse(introspector.status()["automaticExecution"])
        with self.assertRaises(ValueError):
            introspector.report_outcome(executed["id"], rating="useful", source="system")

    def test_reports_require_retained_activation_receipt(self):
        store = TraceStore(capacity=2)
        self.addCleanup(store.close)
        introspector = Introspector(ActivationModel(), store)
        first = introspector.evaluate("synthetic", CONVERSATION_A)
        introspector.evaluate("synthetic", CONVERSATION_A)
        latest = introspector.evaluate("synthetic", CONVERSATION_A)
        with self.assertRaisesRegex(ValueError, "retained activation"):
            introspector.report_outcome(first["traceId"], rating="useful", source="user")
        introspector.report_outcome(latest["traceId"], rating="unknown", source="evaluator")

    def test_wrapper_observation_does_not_change_model(self):
        observed, control = ActivationModel(), ActivationModel()
        introspector = Introspector(observed, self.store, internals=True)
        introspector.evaluate("synthetic", CONVERSATION_A)
        self.assertEqual(observed.status(), control.status())
        self.assertEqual(observed.predict("another sample"), control.predict("another sample"))

    def test_bad_conversation_and_closed_store_do_not_consume_slots(self):
        model = CountingModel()
        introspector = Introspector(model, self.store)
        with self.assertRaises(ValueError):
            introspector.evaluate("synthetic", "person" + "@" + "example.invalid")
        self.assertEqual(model.inspect_calls, 0)
        self.store.close()
        with self.assertRaises(RuntimeError):
            introspector.evaluate("synthetic", CONVERSATION_A)
        self.assertEqual(introspector.status()["conversationCount"], 0)


if __name__ == "__main__":
    unittest.main()
