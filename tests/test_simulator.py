import concurrent.futures
import json
import random
import tempfile
import unittest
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


class SimulatorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        key_patch = patch.object(ai, 'KEY_FILE', Path(tmp.name) / 'api_key.txt')
        key_patch.start()
        self.addCleanup(key_patch.stop)
        self.clock = Clock()
        self.sim = Simulator(clock=self.clock)
        self.sim.modify('mode', {'value': 'Manual ATC'})
        self.sim.modify('generation', {'value': False})
        self.sim.modify('seed', {'value': 1234})

    def advance(self, seconds):
        self.clock.go(seconds)
        return self.sim.state()

    def park(self, lane):
        self.assertTrue(self.sim.add_plane())
        name = f'A{self.sim.next_id - 1:03d}'
        self.assertTrue(self.sim.manual_action({'action': 'LAND', 'id': name, 'lane': lane}))
        travel = (self.sim.aircraft[name]['approach_duration'] + 600) / 100 + 0.1
        self.advance(travel)
        self.assertEqual(self.sim.aircraft[name]['state'], 'parked')
        return name

    def test_capacity_and_concurrent_requests(self):
        self.park(1)
        self.park(2)
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
            results = list(pool.map(lambda _: self.sim.add_plane(), range(20)))
        state = self.sim.state()
        self.assertEqual(sum(results), 10)
        self.assertEqual((state['airborne'], state['parked'], state['total']), (10, 2, 12))
        self.assertEqual(state['metrics']['rejected_arrivals'], 10)

    def test_holding_moves_and_stays_visible(self):
        for _ in range(10):
            self.sim.add_plane()
        first = [(p['x'], p['y']) for p in self.sim.state()['aircraft']]
        self.advance(1)
        second = [(p['x'], p['y']) for p in self.sim.state()['aircraft']]
        self.assertEqual(len(set(first)), 10)
        self.assertNotEqual(first, second)
        self.assertTrue(all(0 < x < 1000 and 0 < y < 390 for x, y in second))

    def test_approach_leaves_holding_without_teleporting(self):
        from aircraft import approach_point, position
        self.sim.add_plane()
        plane = self.sim.aircraft['A001']
        start = (plane['x'], plane['y'])
        self.sim.manual_action({'action': 'LAND', 'id': 'A001', 'lane': 1})
        self.assertEqual((plane['x'], plane['y']), start)
        self.assertEqual(approach_point(start, 0)[:2], start)
        self.assertEqual(approach_point(start, 1)[:2], position('landing', 1, 0)[:2])
        self.advance(.5)
        self.assertNotEqual((plane['x'], plane['y']), start)
        self.assertEqual(plane['state'], 'approach')

    def test_fuel_burn_warning_and_failure(self):
        self.sim.add_plane('Low-Fuel Aircraft')
        self.sim.modify('fuel', {'id': 'A001', 'value': 1})
        self.advance(5)
        self.assertEqual(self.sim.state()['metrics']['failed_scenarios'], 1)
        self.assertEqual(self.sim.state()['total'], 0)
        self.assertTrue(any('Critical fuel warning' in e['message'] for e in self.sim.events))
        self.assertFalse(self.sim.modify('fuel', {'id': 'A001', 'value': 101}))

    def test_traffic_intervals_and_rejections(self):
        for traffic, seconds in [('Low', 30), ('Medium', 10), ('High', 5), ('Extreme', 2)]:
            self.sim.reset()
            self.sim.modify('mode', {'value': 'Manual ATC'})
            self.sim.modify('traffic', {'value': traffic})
            self.sim.modify('generation', {'value': True})
            self.advance(seconds)
            self.assertEqual(self.sim.metrics['generated'], 1)
        self.sim.reset()
        self.sim.modify('mode', {'value': 'Manual ATC'})
        self.sim.modify('interval', {'value': 3.5})
        self.sim.modify('generation', {'value': True})
        self.advance(3.5)
        self.assertEqual(self.sim.metrics['generated'], 1)
        self.sim.modify('generation', {'value': False})
        self.assertIsNone(self.sim.state()['next_arrival'])

    def test_generation_scales_with_all_speeds(self):
        for speed, real in ((100, 10), (200, 5), (500, 2)):
            self.sim.reset()
            self.sim.modify('mode', {'value': 'Manual ATC'})
            self.sim.set_speed(speed)
            self.sim.modify('generation', {'value': True})
            self.advance(real)
            self.assertEqual(self.sim.metrics['generated'], 1)

    def test_automatic_attempt_rejected_at_capacity(self):
        self.park(1)
        self.park(2)
        for _ in range(10):
            self.sim.add_plane()
        self.sim.modify('traffic', {'value': 'Extreme'})
        self.sim.modify('generation', {'value': True})
        self.advance(2)
        self.assertEqual(self.sim.state()['total'], 12)
        self.assertEqual(self.sim.state()['metrics']['rejected_arrivals'], 1)

    def test_weather_timer_speed_and_keep_active(self):
        self.sim.modify('weather', {'value': 'Rain'})
        self.assertEqual(self.sim.state()['weather_remaining_real'], 50)
        self.advance(10)
        self.sim.set_speed(200)
        self.advance(20)
        self.assertEqual(self.sim.state()['weather'], 'Clear')

    def test_weather_duration_restart_and_pause(self):
        self.sim.modify('weather_duration', {'value': 12})
        self.sim.modify('weather', {'value': 'Fog'})
        self.advance(5)
        self.sim.modify('weather', {'value': 'Storm'})
        self.assertEqual(self.sim.state()['weather_remaining_real'], 12)
        self.sim.set_paused(True)
        self.advance(30)
        self.assertEqual(self.sim.state()['weather_remaining_real'], 12)
        self.sim.set_paused(False)
        self.advance(12)
        self.assertEqual(self.sim.state()['weather'], 'Clear')
        self.sim.modify('keep_weather', {'value': True})
        self.sim.modify('weather', {'value': 'Storm'})
        self.advance(100)
        self.assertEqual(self.sim.state()['weather'], 'Storm')
        self.sim.modify('weather', {'value': 'Clear'})
        self.assertEqual(self.sim.state()['weather'], 'Clear')

    def test_weather_changes_movement(self):
        self.sim.add_plane()
        self.sim.manual_action({'action': 'LAND', 'id': 'A001', 'lane': 1})
        self.sim.modify('weather', {'value': 'Fog'})
        self.advance(2.4)
        self.assertEqual(self.sim.aircraft['A001']['state'], 'approach')
        self.sim.modify('weather', {'value': 'Clear'})
        self.advance(4)
        self.assertIn(self.sim.aircraft['A001']['state'], ('taxi_in', 'parked'))

    def test_delays_turnaround_and_pause(self):
        self.park(1)
        self.sim.modify('delay', {'id': 'A001', 'value': 10})
        self.assertGreater(self.sim.aircraft['A001']['ready_at'] - self.sim.sim_time, 3580)
        self.sim.modify('turnaround', {'id': 'A001', 'value': 2})
        self.sim.set_paused(True)
        before = self.sim.sim_time
        self.advance(10)
        self.assertEqual(self.sim.sim_time, before)
        self.sim.modify('weather', {'value': 'Rain'})
        self.assertEqual(self.sim.state()['weather_remaining_real'], 50)
        self.sim.set_paused(False)
        self.advance(2)
        self.assertTrue(self.sim.aircraft['A001']['ready_logged'])

    def test_random_departure_delay_range(self):
        seed = next(n for n in range(1000) if random.Random(f'{n}:delay:A001').random() < 0.15)
        self.sim.modify('seed', {'value': seed})
        self.sim.modify('delays', {'value': True})
        self.park(1)
        extra = self.sim.aircraft['A001']['ready_at'] - self.sim.sim_time - 3000
        self.assertGreaterEqual(extra, 300)
        self.assertLessEqual(extra, 1200)

    def test_diversion_and_metrics(self):
        self.sim.add_plane('Medical Emergency')
        self.assertTrue(self.sim.manual_action({'action': 'DIVERT', 'id': 'A001', 'reason': 'controlled experiment'}))
        self.assertEqual(self.sim.state()['total'], 1)
        self.advance(3)
        self.assertEqual(self.sim.state()['total'], 0)
        self.assertEqual(self.sim.state()['metrics']['diverted_aircraft'], 1)
        self.assertEqual(self.sim.state()['metrics']['successful_landings'], 0)
        self.assertGreater(self.sim.state()['metrics']['average_emergency_handling_seconds'], 0)
        self.assertTrue(any('controlled experiment' in e['message'] for e in self.sim.events))

    def test_random_emergency_uses_existing_aircraft(self):
        self.sim.modify('emergencies', {'value': True})
        self.sim.modify('emergency_probability', {'value': 100})
        self.sim.modify('generation', {'value': True})
        self.advance(10)
        self.assertEqual(self.sim.metrics['generated'], 1)
        self.advance(10)
        self.assertTrue(self.sim.aircraft['A001']['random_emergency'])
        self.assertEqual(self.sim.metrics['generated'], 2)

    def test_day_night_does_not_change_clock(self):
        before = self.sim.state()['sim_time']
        metrics = self.sim.state()['metrics']
        self.sim.modify('day_night', {'value': 'Night'})
        self.assertEqual(self.sim.state()['sim_time'], before)
        self.assertEqual(self.sim.state()['day_night'], 'Night')
        self.assertEqual(self.sim.state()['metrics'], metrics)

    def test_mode_switch_preserves_movement(self):
        self.sim.add_plane()
        self.sim.manual_action({'action': 'LAND', 'id': 'A001', 'lane': 1})
        self.advance(1)
        before = (self.sim.aircraft['A001']['x'], self.sim.aircraft['A001']['phase'])
        self.sim.modify('mode', {'value': 'Python'})
        after = (self.sim.aircraft['A001']['x'], self.sim.aircraft['A001']['phase'])
        self.assertEqual(before, after)
        self.advance(10)
        self.assertEqual(self.sim.aircraft['A001']['state'], 'parked')

    def test_export_replay_and_reset(self):
        self.sim.add_plane('Medical Emergency')
        self.sim.modify('fuel', {'id': 'A001', 'value': 60})
        data = self.sim.export_data()
        self.assertEqual([x['action'] for x in data['scenario_changes'][-2:]], ['add', 'fuel'])
        self.assertNotIn('sk-', json.dumps(data))
        self.advance(1)
        self.assertTrue(self.sim.replay(data, 'Python'))
        self.assertEqual(self.sim.seed, data['seed'])
        self.assertEqual(self.sim.mode, 'Python')
        self.assertGreaterEqual(len(self.sim.runs), 1)
        self.assertTrue(any(e['kind'] == 'scenario' for e in self.sim.history))

    def test_forecast_and_experiment_duration(self):
        self.sim.modify('experiment_duration', {'value': 2})
        self.advance(2)
        self.assertTrue(self.sim.paused)
        c = self.sim.state()['congestion']
        self.assertIn(c['risk'], ('Low', 'Moderate', 'High', 'Critical'))
        self.assertEqual(c['expected_incoming'], 0)

    def test_approach_estimates_respond_to_weather(self):
        self.sim.add_plane()
        clear = self.sim.state()['aircraft'][0]
        self.sim.modify('weather', {'value': 'Storm'})
        storm = self.sim.state()['aircraft'][0]
        self.assertGreater(storm['approach_eta_seconds'], clear['approach_eta_seconds'])
        self.assertGreaterEqual(storm['estimated_landing_wait_seconds'], clear['estimated_landing_wait_seconds'])

    def test_seeded_external_arrivals_match_between_modes(self):
        def run(mode):
            clock = Clock()
            sim = Simulator(clock=clock)
            sim.modify('seed', {'value': 42})
            sim.modify('mode', {'value': mode})
            sim.modify('traffic', {'value': 'Extreme'})
            clock.go(2)
            sim.state()
            return sim.arrival_schedule[0]
        a = run('Python')
        b = run('Manual ATC')
        self.assertEqual((a['time'], a['condition'], a['fuel']), (b['time'], b['condition'], b['fuel']))


class InterfaceTests(unittest.TestCase):
    def test_controls_and_four_pages_exist(self):
        root = Path(__file__).parents[1] / 'dashboard'
        html = (root / 'index.html').read_text()
        js = (root / 'script.js').read_text()
        self.assertEqual(html.count('<button class="nav'), 4)
        for page in ('simulator', 'research', 'about', 'settings'):
            self.assertIn(f'id="{page}"', html)
        for control in ('mode-select', 'add-condition', 'authorise-land', 'divert-aircraft', 'traffic', 'weather-select', 'day-night', 'replay-file'):
            self.assertIn(f'id="{control}"', html)
        for route in ('/api/add', '/api/manual', '/api/modify', '/api/advice', '/api/replay'):
            self.assertIn(route, js)
        self.assertIn("confirm('Reset this simulation?", js)
        self.assertIn("localStorage.setItem('aeroguard-theme'", js)
        for theme in ('dark', 'light', 'system'):
            self.assertIn(f'name="theme" value="{theme}"', html)
        css = (root / 'style.css').read_text()
        self.assertIn('data-weather=Storm', css)
        self.assertIn('data-time=Night', css)

    def test_direct_api_and_exports(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch.object(ai, 'KEY_FILE', Path(tmp.name) / 'api_key.txt'):
            import main
            clock = Clock()
            with patch.object(main, 'sim', Simulator(clock=clock)):
                self.assertTrue(main.change('/api/add', {'condition': 'Medical Emergency'})['ok'])
                self.assertIn('diverted_aircraft', main.csv_data())
                self.assertEqual(main.sim.export_data()['current_run']['total_generated'], 1)
                self.assertFalse(main.change('/api/modify', {'action': 'speed', 'value': 300})['ok'])
                self.assertFalse(main.change('/api/reset', {})['ok'])
                self.assertEqual(main.sim.state()['total'], 1)
                self.assertTrue(main.change('/api/reset', {'confirmed': True})['ok'])

    def test_flask_routes_when_installed(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch.object(ai, 'KEY_FILE', Path(tmp.name) / 'api_key.txt'):
            import main
            if not hasattr(main, 'app'):
                self.skipTest('Flask not installed in this Python environment')
            with patch.object(main, 'sim', Simulator(clock=Clock())):
                client = main.app.test_client()
                response = client.get('/')
                self.assertEqual(response.status_code, 200)
                response.close()
                for path in ('/dashboard/style.css', '/dashboard/script.js'):
                    response = client.get(path)
                    self.assertEqual(response.status_code, 200)
                    response.close()
                self.assertTrue(client.post('/api/modify', json={'action': 'mode', 'value': 'Manual ATC'}).json['ok'])
                self.assertTrue(client.post('/api/add', json={'condition': 'Critical Emergency'}).json['ok'])
                self.assertEqual(client.get('/api/state').json['total'], 1)
                self.assertTrue(client.post('/api/manual', json={'action': 'LAND', 'id': 'A001', 'lane': 1}).json['ok'])
                denied = client.post('/api/manual', json={'action': 'DEPART', 'id': 'A001'}).json
                self.assertFalse(denied['ok'])
                self.assertIn('Operation conflicts', denied['error'])
                self.assertIn('diverted_aircraft', client.get('/api/results.csv').text)
                self.assertIn('scenario_changes', client.get('/api/results.json').json)


if __name__ == '__main__':
    unittest.main()
