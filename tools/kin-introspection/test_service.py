import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import uuid

from bus_events import as_mcp_event, receipt_event, wake_hint
from inspect_log import events
from mcp_adapter import call_tool, tools_list
from packets import canonical_json, example_packet
from service import IntrospectionService, decode_request, serve
from trace_store import TraceStore


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = IntrospectionService(internals=True)
        self.addCleanup(self.service.store.close)

    def test_mcp_tool_adapter_observes_and_independently_reads_actual_receipt(self):
        packet = example_packet()
        result = call_tool(self.service, 'kin_introspection_observe', {'packet': packet})
        read = call_tool(self.service, 'kin_introspection_read', {'mailboxId': result['mailboxId']})
        self.assertEqual(read['records'][0]['id'], result['traceId'])
        data = read['records'][0]['data']
        self.assertEqual(data['scores'], result['scores'])
        self.assertEqual(data['modelDigest'], result['modelDigest'])
        self.assertEqual(len(data['hidden']), 16)
        self.assertEqual(len(data['logits']), 5)
        self.assertEqual(data['inputTelemetryEvidence'], 'caller-supplied')
        self.assertNotIn('features', data)
        self.assertEqual(len(tools_list()), 4)

    def test_duplicate_packet_does_not_rerun_or_emit_again(self):
        packet = example_packet()
        first = self.service.observe(packet)
        second = self.service.observe(copy.deepcopy(packet))
        self.assertTrue(second['duplicate'])
        self.assertEqual(first['traceId'], second['traceId'])
        self.assertEqual(self.service.store.status()['cursor'], 1)

    def test_receipt_lookup_uses_id_even_if_feedback_arrives_after_model_pass(self):
        evaluate = self.service.inspector.evaluate_features
        def interleaved(*args, **kwargs):
            result = evaluate(*args, **kwargs)
            self.service.inspector.report_outcome(result['traceId'], rating='unknown', source='system')
            return result
        self.service.inspector.evaluate_features = interleaved
        result = self.service.observe(example_packet())
        self.assertEqual(result['cursor'], 1)
        self.assertEqual(result['event']['data']['kind'], 'activation.evaluated')

    def test_huge_numeric_field_does_not_kill_stdio_session(self):
        packet = example_packet(signals={'tool_failure': {'value': 10**1000, 'source': 'measured'}})
        incoming = io.BytesIO(canonical_json({'id': 1, 'method': 'observe', 'params': {'packet': packet}}) + b'\n' +
                              canonical_json({'id': 2, 'method': 'status', 'params': {}}) + b'\n')
        outgoing = io.BytesIO()
        serve(self.service, incoming, outgoing)
        responses = [json.loads(line) for line in outgoing.getvalue().splitlines()]
        self.assertEqual(responses[0]['error'], 'invalid_request')
        self.assertEqual(responses[1]['id'], 2)
        self.assertIn('result', responses[1])

    def test_same_identity_with_changed_data_is_rejected(self):
        packet = example_packet()
        self.service.observe(packet)
        packet['trigger'] = 'turn'
        with self.assertRaises(ValueError):
            self.service.observe(packet)

    def test_stale_packets_after_dedup_eviction_are_rejected(self):
        svc = IntrospectionService(cache_capacity=1)
        self.addCleanup(svc.store.close)
        packet = example_packet()
        svc.observe(packet)
        svc.observe(example_packet(conversation_id=packet['conversationId'], sequence=1))
        with self.assertRaises(ValueError):
            svc.observe(packet)

    def test_pagination_does_not_skip_records_and_hints_are_high_water_marks(self):
        p = example_packet()
        for seq in range(3):
            result = self.service.observe(example_packet(conversation_id=p['conversationId'], sequence=seq))
        first = self.service.read(mailbox_id=result['mailboxId'], limit=1)
        self.assertEqual((first['nextCursor'], first['availableThrough'], first['hasMore']), (1, 3, True))
        second = self.service.read(mailbox_id=result['mailboxId'], after=first['nextCursor'])
        self.assertEqual([r['seq'] for r in second['records']], [2, 3])
        hint = wake_hint(second['records'][-1])
        self.assertEqual(hint['data']['availableThrough'], 3)

    def test_new_mailbox_generation_is_explicit(self):
        with self.assertRaises(ValueError):
            self.service.read(mailbox_id=str(uuid.uuid4()))

    def test_gap_survives_tool_read(self):
        store = TraceStore(capacity=1)
        svc = IntrospectionService(store=store)
        self.addCleanup(store.close)
        p = example_packet()
        svc.observe(p)
        result = svc.observe(example_packet(conversation_id=p['conversationId'], sequence=1))
        read = svc.read(mailbox_id=result['mailboxId'])
        self.assertTrue(read['gap'])
        self.assertEqual(read['nextCursor'], 2)

    def test_private_derived_not_enabled_by_packet(self):
        p = example_packet()
        p['dataClass'] = 'private-derived'
        with self.assertRaises(ValueError):
            self.service.observe(p)
        self.assertFalse(self.service.status()['privateDerivedAllowed'])

    def test_feedback_is_a_report_not_training(self):
        result = self.service.observe(example_packet())
        prior_steps = self.service.model.status()['trainingSteps']
        report = self.service.handle('feedback', {'traceId': result['traceId'], 'rating': 'useful', 'source': 'user'})
        self.assertEqual(report['data']['evidence'], 'reported')
        self.assertEqual(self.service.model.status()['trainingSteps'], prior_steps)

    def test_bus_is_transport_neutral_and_wake_does_not_carry_trace_data(self):
        self.service.observe(example_packet())
        receipt = self.service.store.snapshot()[0]
        event = receipt_event(receipt)
        self.assertEqual(event['specversion'], '1.0')
        hint = wake_hint(receipt)
        adapted = as_mcp_event(hint)
        self.assertEqual(adapted['eventId'], hint['id'])
        self.assertEqual(set(adapted['data']), {'mailboxId', 'availableThrough'})
        self.assertLess(len(canonical_json(adapted)), 512)
        self.assertNotIn('scores', canonical_json(adapted).decode())
        self.assertNotIn('modelDigest', canonical_json(adapted).decode())

    def test_invalid_timestamps_cannot_smuggle_raw_text_to_wake(self):
        self.service.observe(example_packet())
        receipt = self.service.store.snapshot()[0]
        hint = wake_hint(receipt)
        receipt['time'] = 'RAW_PRIVATE_TEXT'
        hint['time'] = 'RAW_PRIVATE_TEXT'
        with self.assertRaises(ValueError):
            receipt_event(receipt)
        with self.assertRaises(ValueError):
            as_mcp_event(hint)

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'FIFO unavailable')
    def test_inspector_rejects_fifo_without_waiting_for_a_writer(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fifo'
            os.mkfifo(path)
            with self.assertRaises(ValueError):
                list(events(path))

    def test_request_bounds_duplicates_and_nonfinite_are_rejected(self):
        for raw in (b'{"id":1,"id":2,"method":"status","params":{}}', b'{"id":1,"method":"status","params":{"x":NaN}}', b' ' * 8193):
            with self.assertRaises(ValueError):
                decode_request(raw)

    def test_stdio_errors_do_not_echo_private_input(self):
        incoming = io.BytesIO(b'{"id":1,"method":"status","params":{"private":"PRIVATE_MARKER"}}\n')
        outgoing = io.BytesIO()
        serve(self.service, incoming, outgoing)
        self.assertNotIn(b'PRIVATE_MARKER', outgoing.getvalue())
        self.assertEqual(json.loads(outgoing.getvalue())['error'], 'invalid_request')

    def test_oversized_frame_ends_session_without_processing_tail(self):
        incoming = io.BytesIO(b'x' * 8193 + b'\n{"id":1,"method":"status","params":{}}\n')
        outgoing = io.BytesIO()
        serve(self.service, incoming, outgoing)
        self.assertEqual(len(outgoing.getvalue().splitlines()), 1)
        self.assertEqual(json.loads(outgoing.getvalue())['error'], 'request_too_large')

    def test_inspector_rejects_incomplete_tail(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'partial.jsonl'
            path.write_bytes(b'{"schema":"kin.introspection/0.1"')
            with self.assertRaises(ValueError):
                list(events(path))
            with self.assertRaises(ValueError):
                list(events(path, follow=True, timeout=0.03))

    def test_separate_process_reads_live_journal_while_producer_is_alive(self):
        directory = Path(__file__).parent
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp) / 'live.jsonl'
            producer = subprocess.Popen([sys.executable, '-u', str(directory / 'service.py'), '--internals', '--journal', str(journal)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            reader = None
            try:
                def request(identifier, method, params):
                    producer.stdin.write(canonical_json({'id': identifier, 'method': method, 'params': params}) + b'\n')
                    producer.stdin.flush()
                    return json.loads(producer.stdout.readline())
                status = request(0, 'status', {})
                self.assertTrue(status['result']['store']['journal']['writable'])
                reader = subprocess.Popen([sys.executable, '-u', str(directory / 'inspect_log.py'), str(journal), '--follow', '--limit', '2', '--timeout', '3'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                p = example_packet()
                first = request(1, 'observe', {'packet': p})['result']
                second = request(2, 'observe', {'packet': example_packet(conversation_id=p['conversationId'], sequence=1)})['result']
                output, error = reader.communicate(timeout=5)
                self.assertEqual(reader.returncode, 0, error)
                received = [json.loads(line) for line in output.splitlines()]
                self.assertEqual([event['id'] for event in received], [first['traceId'], second['traceId']])
                self.assertIsNone(producer.poll(), 'writer must still be running during independent read')
                self.assertEqual(received[0]['data']['modelDigest'], first['modelDigest'])
            finally:
                if reader is not None:
                    if reader.poll() is None:
                        reader.kill()
                        reader.communicate()
                    for handle in (reader.stdout, reader.stderr):
                        handle.close()
                producer.terminate()
                producer.communicate(timeout=3)
                producer.stdin.close()
                producer.stdout.close()
                producer.stderr.close()


if __name__ == '__main__':
    unittest.main()
