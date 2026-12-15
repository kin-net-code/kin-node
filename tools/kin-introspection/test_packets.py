import copy
import unittest

from packets import SIGNALS, compile_packet, example_packet


class PacketTests(unittest.TestCase):
    def test_explicit_empty_fixture_means_all_unknown(self):
        x, meta = compile_packet(example_packet(signals={}))
        self.assertEqual(x, [0.0] * 48)
        self.assertEqual(meta['unknownCount'], 16)

    def test_representation_preserves_unknown_zero_and_source(self):
        p = example_packet(signals={
            "user_correction": {"value": 0, "source": "measured"},
            "explicit_uncertainty": {"value": 1, "source": "reported"},
        })
        x, meta = compile_packet(p)
        self.assertEqual(len(x), 48)
        self.assertEqual(x[:3], [0, 1, 0])
        self.assertEqual(x[16:19], [1, 1, 0])
        self.assertEqual(x[32:35], [0, 1, 0])
        self.assertEqual((meta['measuredCount'], meta['reportedCount'], meta['unknownCount']), (1, 1, 14))

    def test_rejects_extra_text_fields(self):
        p = example_packet()
        p['text'] = 'not transportable'
        with self.assertRaises(ValueError):
            compile_packet(p)

    def test_rejects_unknown_signal_and_nested_text(self):
        for signals in ({'anything': {'value': 1, 'source': 'reported'}},
                        {'tool_failure': {'value': 1, 'source': 'measured', 'text': 'secret'}}):
            with self.assertRaises(ValueError):
                compile_packet(example_packet(signals=signals))

    def test_nonfinite_boolean_range_and_unknown_are_not_silent(self):
        for value, source in [(float('nan'), 'measured'), (10**1000, 'measured'), (True, 'reported'), (1.1, 'reported'), (-1, 'measured'), (0, 'unknown'), (None, 'reported')]:
            with self.assertRaises(ValueError):
                compile_packet(example_packet(signals={'tool_failure': {'value': value, 'source': source}}))

    def test_private_data_requires_run_policy(self):
        p = example_packet()
        p['dataClass'] = 'private-derived'
        with self.assertRaises(ValueError):
            compile_packet(p)
        self.assertEqual(len(compile_packet(p, allow_private=True)[0]), 48)

    def test_complete_packet_is_small_and_input_not_mutated(self):
        p = example_packet(signals={k: {'value': 1, 'source': 'reported'} for k in SIGNALS})
        original = copy.deepcopy(p)
        _, meta = compile_packet(p)
        self.assertLess(meta['packetBytes'], 2048)
        self.assertEqual(p, original)

    def test_identifiers_trigger_and_sequence_are_bounded(self):
        for key, value in [('conversationId','real-account-name'), ('observationId','no'), ('trigger','continuous'), ('sequence',-1), ('sequence',True)]:
            p = example_packet()
            p[key] = value
            with self.assertRaises(ValueError):
                compile_packet(p)


if __name__ == '__main__':
    unittest.main()
