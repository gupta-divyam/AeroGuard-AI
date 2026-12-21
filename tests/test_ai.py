import io
import json
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

import ai
from simulator import Simulator


class Clock:
    def __init__(self):
        self.t = 0

    def __call__(self):
        return self.t

    def go(self, seconds):
        self.t += seconds


class AITests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.key_file = Path(tmp.name) / 'api_key.txt'
        key_patch = patch.object(ai, 'KEY_FILE', self.key_file)
        key_patch.start()
        self.addCleanup(key_patch.stop)

    def fake_key(self):
        self.key_file.write_text('sk-' + 'x' * 30)

    def wait_for(self, check):
        for _ in range(100):
            if check():
                return
            time.sleep(0.001)
        self.fail('background task did not complete')

    def test_missing_and_invalid_key(self):
        self.assertEqual(ai.key_status(), 'Missing API key')
        self.key_file.write_text('invalid')
        self.assertEqual(ai.key_status(), 'Invalid credentials')
        self.assertEqual(ai.read_key(), '')
        self.key_file.write_text('')
        self.assertEqual(Simulator(clock=Clock()).ai_status, 'Missing API key')

    def test_key_change_starts_connection_check(self):
        sim = Simulator(clock=Clock(), ai_check=lambda: 0.01)
        self.assertEqual(sim.state()['ai_status'], 'Missing API key')
        self.fake_key()
        sim.state()
        self.wait_for(lambda: sim.ai_probe is None or sim.ai_probe.done())
        state = sim.state()
        self.assertEqual(state['ai_status'], 'Connected')
        self.assertNotIn(ai.read_key(), json.dumps(state))

    def test_probe_reports_credit_failure(self):
        self.fake_key()
        def check():
            raise ai.AIError('Insufficient credits', 'credit_balance_exhausted')
        sim = Simulator(clock=Clock(), ai_check=check)
        self.wait_for(lambda: sim.ai_probe.done())
        self.assertEqual(sim.state()['ai_status'], 'Insufficient credits')
        self.assertFalse(sim.ai_enabled)

    def test_invalid_ai_uses_fallback(self):
        self.fake_key()
        clock = Clock()
        sim = Simulator(clock=clock, ai_func=lambda data: ({'action': 'land', 'id': 'A999', 'lane': 2}, 0.1), ai_check=lambda: 0.01)
        self.wait_for(lambda: sim.ai_probe.done())
        sim.state()
        sim.add_plane()
        self.wait_for(lambda: sim.ai_future.done())
        sim.state()
        self.assertEqual(sim.metrics['invalid_ai'], 1)
        self.assertEqual(sim.metrics['fallbacks'], 1)
        self.assertEqual(sim.active, 'A001')
        self.assertEqual(sim.aircraft['A001']['lane'], 1)

    def test_timeout_uses_fallback(self):
        self.fake_key()
        clock = Clock()
        sim = Simulator(clock=clock, ai_func=lambda data: (time.sleep(0.1), 0.1), ai_check=lambda: 0.01)
        self.wait_for(lambda: sim.ai_probe.done())
        sim.state()
        sim.add_plane()
        clock.go(5)
        sim.state()
        self.assertEqual(sim.ai_status, 'Connection failure')
        self.assertEqual(sim.active, 'A001')
        self.assertEqual(sim.metrics['fallbacks'], 1)

    def test_api_failure_is_sanitized(self):
        self.fake_key()
        with patch('urllib.request.urlopen', side_effect=TimeoutError('private detail')):
            with self.assertRaises(ai.AIError) as found:
                ai.check_connection()
        self.assertEqual(found.exception.status, 'Connection failure')
        self.assertEqual(found.exception.code, 'timeout')
        self.assertNotIn('private detail', str(found.exception))

    def test_minimal_request_and_recommendation_parse(self):
        self.fake_key()
        reply = {'choices': [{'message': {'content': json.dumps({'action': 'land', 'id': 'A001', 'lane': 1, 'reason': 'Lane open'})}}]}
        with patch('urllib.request.urlopen', return_value=io.BytesIO(json.dumps(reply).encode())) as call:
            latency = ai.check_connection()
        self.assertGreaterEqual(latency, 0)
        sent = json.loads(call.call_args.args[0].data)
        self.assertEqual(sent['model'], ai.MODEL)
        self.assertEqual(sent['max_completion_tokens'], 2)
        with patch('urllib.request.urlopen', return_value=io.BytesIO(json.dumps(reply).encode())):
            answer, _ = ai.recommend({'eligible_operations': [{'action': 'land', 'id': 'A001', 'lane': 1}]})
        self.assertEqual(answer['id'], 'A001')

    def test_insufficient_credits_and_invalid_credentials(self):
        self.fake_key()
        for status, code, expected in ((429, 'credit_balance_exhausted', 'Insufficient credits'), (401, 'invalid_api_key', 'Invalid credentials')):
            body = io.BytesIO(json.dumps({'error': {'code': code, 'type': 'insufficient_quota'}}).encode())
            error = urllib.error.HTTPError(ai.URL, status, 'ignored', {}, body)
            with patch('urllib.request.urlopen', side_effect=error):
                with self.assertRaises(ai.AIError) as found:
                    ai.check_connection()
            self.assertEqual(found.exception.status, expected)
            self.assertEqual(found.exception.code, code)
            error.close()

    def test_model_and_rate_limit_status(self):
        self.assertEqual(ai.http_status(404, 'model_not_found', ''), 'Model unavailable')
        self.assertEqual(ai.http_status(429, 'rate_limit_exceeded', 'rate_limit_error'), 'Rate limited')
        self.assertEqual(ai.http_status(429, 'insufficient_quota', 'insufficient_quota'), 'Quota or billing limit')

    def test_ai_mode_makes_independent_diversion(self):
        self.fake_key()
        clock = Clock()
        rec = {'action': 'DIVERT', 'id': 'A001', 'reason': 'Predicted congestion', 'congestion': 'High'}
        sim = Simulator(clock=clock, ai_func=lambda data: (rec, 0.2), ai_check=lambda: 0.01)
        self.wait_for(lambda: sim.ai_probe.done())
        sim.state()
        sim.add_plane()
        self.wait_for(lambda: sim.ai_future.done())
        sim.state()
        self.assertEqual(sim.aircraft['A001']['state'], 'diverting')
        self.assertEqual(sim.last_decision['source'], 'AI automatic')
        self.assertEqual(sim.metrics['ai_requests'], 1)

    def test_python_mode_makes_no_ai_scheduling_request(self):
        self.fake_key()
        calls = []
        sim = Simulator(clock=Clock(), ai_func=lambda data: calls.append(data), ai_check=lambda: 0.01)
        self.wait_for(lambda: sim.ai_probe.done())
        sim.state()
        sim.modify('mode', {'value': 'Python'})
        sim.add_plane()
        self.assertEqual(sim.aircraft['A001']['state'], 'approach')
        self.assertEqual(sim.metrics['ai_requests'], 0)
        self.assertEqual(calls, [])

    def test_manual_ai_advice_does_not_execute_until_accepted(self):
        self.fake_key()
        rec = {'action': 'LAND', 'id': 'A001', 'lane': 1, 'reason': 'Lane open', 'congestion': 'Low'}
        sim = Simulator(clock=Clock(), ai_func=lambda data: (rec, 0.1), ai_check=lambda: 0.01)
        self.wait_for(lambda: sim.ai_probe.done())
        sim.state()
        sim.modify('mode', {'value': 'Manual ATC'})
        sim.add_plane()
        self.assertTrue(sim.ask_ai('A001'))
        self.wait_for(lambda: sim.advice_future.done())
        sim.state()
        self.assertEqual(sim.aircraft['A001']['state'], 'waiting')
        self.assertEqual(sim.advice['status'], 'Ready')
        self.assertTrue(sim.accept_advice())
        self.assertEqual(sim.aircraft['A001']['state'], 'approach')
        self.assertEqual(sim.metrics['advice_accepted'], 1)

    def test_manual_mode_without_ai_does_not_fallback(self):
        sim = Simulator(clock=Clock())
        sim.modify('mode', {'value': 'Manual ATC'})
        sim.add_plane()
        self.assertFalse(sim.ask_ai('A001'))
        self.assertEqual(sim.aircraft['A001']['state'], 'waiting')
        self.assertEqual(sim.metrics['fallbacks'], 0)

    def test_manual_advice_reject_and_outdated(self):
        self.fake_key()
        rec = {'action': 'LAND', 'id': 'A001', 'lane': 1, 'reason': 'Open lane', 'congestion': 'Low'}
        sim = Simulator(clock=Clock(), ai_func=lambda data: (rec, 0.1), ai_check=lambda: 0.01)
        self.wait_for(lambda: sim.ai_probe.done())
        sim.state()
        sim.modify('mode', {'value': 'Manual ATC'})
        sim.add_plane()
        self.assertTrue(sim.ask_ai('A001'))
        self.wait_for(lambda: sim.advice_future.done())
        sim.state()
        self.assertTrue(sim.reject_advice())
        self.assertEqual(sim.metrics['advice_rejected'], 1)
        self.assertEqual(sim.aircraft['A001']['state'], 'waiting')
        self.assertTrue(sim.ask_ai('A001'))
        self.wait_for(lambda: sim.advice_future.done())
        sim.state()
        sim.modify('weather', {'value': 'Fog'})
        self.assertFalse(sim.accept_advice())
        self.assertEqual(sim.aircraft['A001']['state'], 'waiting')

    def test_repeated_ai_wait_uses_python_fallback(self):
        self.fake_key()
        clock = Clock()
        rec = {'action': 'WAIT', 'reason': 'Observe traffic', 'congestion': 'Low'}
        sim = Simulator(clock=clock, ai_func=lambda data: (rec, 0.1), ai_check=lambda: 0.01)
        self.wait_for(lambda: sim.ai_probe.done())
        sim.state()
        sim.add_plane()
        for i in range(3):
            self.wait_for(lambda: sim.ai_future.done())
            sim.state()
            if i < 2:
                clock.go(3)
                sim.state()
        self.assertEqual(sim.aircraft['A001']['state'], 'approach')
        self.assertGreaterEqual(sim.metrics['fallbacks'], 1)


if __name__ == '__main__':
    unittest.main()
