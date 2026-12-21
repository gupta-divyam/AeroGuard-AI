import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import ai
import scheduler
from simulator import Simulator


class Clock:
    def __init__(self):
        self.t = 0

    def __call__(self):
        return self.t

    def go(self, seconds):
        self.t += seconds


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        key_patch = patch.object(ai, 'KEY_FILE', Path(tmp.name) / 'api_key.txt')
        key_patch.start()
        self.addCleanup(key_patch.stop)
        self.clock = Clock()
        self.sim = Simulator(clock=self.clock)
        self.sim.modify('generation', {'value': False})
        self.sim.modify('mode', {'value': 'Manual ATC'})

    def advance(self, seconds):
        self.clock.go(seconds)
        return self.sim.state()

    def park_two(self):
        for lane in (1, 2):
            self.sim.add_plane()
            self.sim.manual_action({'action': 'LAND', 'id': f'A{lane:03d}', 'lane': lane})
            travel = (self.sim.aircraft[f'A{lane:03d}']['approach_duration'] + 600) / 100 + 0.1
            self.advance(travel)

    def test_lane_reservation_and_runway_exclusivity(self):
        self.sim.add_plane()
        self.assertTrue(self.sim.manual_action({'action': 'LAND', 'id': 'A001', 'lane': 1}))
        self.assertEqual(self.sim.lanes[1], 'A001')
        self.sim.add_plane()
        self.assertFalse(self.sim.manual_action({'action': 'LAND', 'id': 'A002', 'lane': 2}))
        self.assertEqual(self.sim.active, 'A001')
        travel = (self.sim.aircraft['A001']['approach_duration'] + 600) / 100 + 0.1
        self.advance(travel)
        self.assertTrue(self.sim.manual_action({'action': 'LAND', 'id': 'A002', 'lane': 2}))

    def test_emergency_priority_and_manual_deviation(self):
        self.sim.add_plane('Normal Aircraft')
        self.sim.add_plane('Medical Emergency')
        self.assertEqual(scheduler.waiting(self.sim)[0]['id'], 'A002')
        self.assertTrue(self.sim.manual_action({'action': 'LAND', 'id': 'A001', 'lane': 1}))
        self.assertEqual(self.sim.metrics['deviations'], 1)

    def test_full_terminal_mandatory_diversion_all_modes(self):
        self.park_two()
        self.sim.add_plane('Medical Emergency')
        self.assertEqual(self.sim.aircraft['A003']['state'], 'diverting')
        self.assertEqual(self.sim.metrics['departures'], 0)
        self.assertFalse(scheduler.eligible(self.sim))
        self.sim.modify('mode', {'value': 'Python'})
        self.advance(3)
        self.assertEqual(self.sim.metrics['diverted'], 1)

    def test_eligible_departure_and_manual_rules(self):
        self.park_two()
        self.assertFalse(scheduler.eligible(self.sim))
        self.assertFalse(self.sim.manual_action({'action': 'DEPART', 'id': 'A001'}))
        self.advance(30)
        self.assertEqual([a['id'] for a in scheduler.eligible(self.sim)], ['A001', 'A002'])
        self.assertTrue(self.sim.manual_action({'action': 'DEPART', 'id': 'A002'}))
        self.assertEqual(self.sim.active, 'A002')
        self.assertEqual(self.sim.metrics['deviations'], 1)

    def test_python_departure_before_normal_landing(self):
        self.park_two()
        self.sim.add_plane()
        self.advance(30)
        self.sim.modify('mode', {'value': 'Python'})
        self.assertEqual(self.sim.active, 'A001')
        self.assertEqual(self.sim.aircraft['A003']['state'], 'waiting')

    def test_python_diverts_when_fuel_cannot_last_for_lane(self):
        self.park_two()
        self.sim.add_plane('Normal Aircraft')
        self.sim.modify('condition', {'id': 'A003', 'value': 'Low-Fuel Aircraft'})
        self.sim.modify('fuel', {'id': 'A003', 'value': 10.1})
        self.sim.modify('weather', {'value': 'Fog'})
        self.sim.modify('mode', {'value': 'Python'})
        self.assertEqual(self.sim.aircraft['A003']['state'], 'diverting')
        self.assertEqual(self.sim.last_decision['source'], 'Python automatic')

    def test_invalid_ai_choice_is_rejected(self):
        self.sim.add_plane()
        self.assertFalse(scheduler.valid_choice(self.sim, {'action': 'LAND', 'id': 'A999', 'lane': 1}))
        self.assertFalse(scheduler.valid_choice(self.sim, {'action': 'DEPART', 'id': 'A001'}))
        self.assertTrue(scheduler.valid_choice(self.sim, {'action': 'HOLD', 'id': 'A001'}))
        self.assertTrue(scheduler.valid_choice(self.sim, {'action': 'WAIT'}))


if __name__ == '__main__':
    unittest.main()
