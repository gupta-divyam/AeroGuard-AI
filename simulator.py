import math
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import ai
import scheduler
from aircraft import approach_point, diversion, holding, position
from config import CONDITIONS, FUEL_PER_SIM_MINUTE, LANES, MAX_AIRBORNE, MAX_TOTAL, PHASE_TIME, SPEEDS, TRAFFIC_INTERVALS, TURNAROUND, WEATHER, WEATHER_DURATION


class Simulator:
    def __init__(self, clock=None, ai_func=None, ai_check=None):
        self.clock = clock or time.monotonic
        self.ai_func = ai_func or ai.recommend
        self.ai_check = ai_check or ai.check_connection
        self.lock = threading.RLock()
        self.executor = ThreadPoolExecutor(max_workers=2)
        self.runs = []
        self.reset()

    def reset(self):
        with self.lock:
            if getattr(self, "sim_time", 0) > 0:
                self.runs.append(self.run_record())
            self.aircraft = {}
            self.lanes = {lane: None for lane in LANES}
            self.active = None
            self.next_id = 1
            self.arrival_attempt = 0
            self.arrival_schedule = []
            self.sim_time = 0.0
            self.real_elapsed = 0.0
            self.last_real = self.clock()
            self.speed = 100
            self.paused = False
            self.generation_on = True
            self.automation = True
            self.mode = "AI"
            self.mode_history = ["AI"]
            self.traffic = "Medium"
            self.custom_interval = 1000
            self.next_gen_at = 1000
            self.weather = "Clear"
            self.weather_duration = WEATHER_DURATION
            self.weather_end = None
            self.keep_weather = False
            self.delay_on = False
            self.emergency_on = False
            self.emergency_probability = 0.05
            self.day_night = "Day"
            self.seed = random.SystemRandom().randrange(1, 1000000000)
            self.experiment_duration = None
            self.experiment_done = False
            self.replay_queue = []
            self.scenario_changes = []
            self.random_events = []
            self.events = []
            self.history = []
            self.flags = set()
            self.last_error = ""
            self.next_decision_at = 0
            self.wait_streak = 0
            self.last_decision = None
            self.decision_version = 0
            self.advice = None
            self.manual_advice_requests = 0
            self.advice_future = None
            self.advice_signature = None
            self.metrics = {k: 0 for k in ("generated", "landings", "departures", "diverted", "rejected_arrivals", "wait_total", "wait_max", "emergency_total", "emergency_count", "emergency_landings", "emergency_diversions", "emergency_failures", "failed", "fuel_landing_total", "occupancy_time", "runway_time", "ai_requests", "invalid_ai", "fallbacks", "ai_latency_total", "ai_responses", "user_decisions", "rejected_user", "advice_accepted", "advice_rejected", "deviations", "conflicts")}
            self.ai_status = ai.key_status()
            self.ai_enabled = False
            self.key_stamp = ai.key_stamp()
            self.ai_probe = None
            self.ai_retry_at = 0
            self.ai_future = None
            self.ai_since = 0
            self.ai_signature = None
            self._log("Simulator ready.")
            if self.ai_status == "Checking connection":
                self._start_probe()
            else:
                self._log("AI: " + self.ai_status + ". Python fallback available.", "warning")

    def _log(self, message, level="normal", kind="operation"):
        item = {"time": round(self.sim_time, 2), "message": message, "level": level, "kind": kind}
        self.events.append(item)
        self.events = self.events[-150:]
        self.history.append(item)

    def _once(self, key, message, level="warning"):
        if key not in self.flags:
            self.flags.add(key)
            self._log(message, level)

    def _start_probe(self):
        self.ai_status = "Checking connection"
        self.ai_probe = self.executor.submit(self.ai_check)
        self.ai_retry_at = 0

    def _refresh_ai(self):
        stamp = ai.key_stamp()
        if stamp != self.key_stamp:
            self.key_stamp = stamp
            self.ai_status = ai.key_status()
            self.ai_enabled = False
            self.ai_probe = None
            self.ai_future = None
            self.ai_signature = None
            self._log("AI: " + self.ai_status + ".")
            if self.ai_status == "Checking connection":
                self._start_probe()
        if self.ai_probe and self.ai_probe.done():
            try:
                self.ai_probe.result()
                self.ai_status = "Connected"
                self.ai_enabled = True
                self._log("AI connection verified.")
            except ai.AIError as e:
                self.ai_status = e.status
                self.ai_enabled = False
                self.ai_retry_at = self.clock() + 60 if e.status == "Connection failure" else 0
                self._log("AI: " + e.status + ". Python fallback available.", "warning")
            except Exception:
                self.ai_status = "API error"
                self.ai_enabled = False
                self._log("AI: API error. Python fallback available.", "warning")
            self.ai_probe = None
        if not self.ai_probe and self.ai_status == "Connection failure" and self.ai_retry_at and self.clock() >= self.ai_retry_at:
            self._start_probe()

    def interval(self):
        return self.custom_interval if self.traffic == "Custom" else TRAFFIC_INTERVALS[self.traffic]

    def _rng(self, label):
        return random.Random(f"{self.seed}:{label}")

    def _record_change(self, action, data):
        self.scenario_changes.append({"time": round(self.sim_time, 2), "action": action, "data": data})

    def _add(self, condition="Normal Aircraft", manual=False, replay=False, attempt=None):
        name = f"A{self.next_id:03d}"
        rng = self._rng("arrival:" + str(attempt) if attempt is not None else "aircraft:" + name)
        if condition == "Random Aircraft":
            condition = rng.choice(list(CONDITIONS))
        low, high, severity, color = CONDITIONS[condition]
        fuel = float(rng.randint(low, high))
        if attempt is not None:
            self.arrival_schedule.append({"attempt": attempt, "time": round(self.sim_time, 2), "condition": condition, "fuel": fuel, "admitted": scheduler.can_add(self)})
        if not scheduler.can_add(self):
            self.metrics["rejected_arrivals"] += 1
            self._once("capacity", "Arrival rejected: aircraft capacity reached.")
            return False
        self.next_id += 1
        slots = {a["slot"] for a in self.aircraft.values() if a["state"] in ("waiting", "diverting")}
        slot = next(i for i in range(MAX_AIRBORNE) if i not in slots)
        x, y, angle = holding(slot, self.sim_time)
        self.aircraft[name] = {"id": name, "state": "waiting", "condition": condition, "severity": severity, "color": color, "fuel": fuel, "lane": None, "created_at": self.sim_time, "parked_at": None, "ready_at": None, "phase": 0.0, "x": x, "y": y, "angle": angle, "slot": slot, "ready_logged": False, "warn25": False, "warn10": False, "random_emergency": False, "emergency_at": self.sim_time if severity >= 2 else None, "source_attempt": attempt}
        self.metrics["generated"] += 1
        self.decision_version += 1
        self.next_gen_at = self.sim_time + self.interval()
        self.flags.discard("capacity")
        self._log(f"Aircraft {name} entered airspace: {condition}, fuel {fuel:.0f}%.")
        if severity >= 2:
            self._log(f"Emergency notification: {name} — {condition}.", "warning", "emergency")
        if manual and not replay:
            self._record_change("add", {"condition": condition})
        if not manual and self.emergency_on and rng.random() < self.emergency_probability:
            event_rng = self._rng("emergency:" + str(attempt))
            self.random_events.append({"id": name, "time": self.sim_time + event_rng.randint(100, 900), "condition": event_rng.choice(["Medical Emergency", "Technical Malfunction", "Critical Emergency", "Low-Fuel Aircraft"])})
        return True

    def add_plane(self, condition="Normal Aircraft"):
        with self.lock:
            self.tick()
            if condition not in CONDITIONS and condition != "Random Aircraft":
                return self._reject("Unknown aircraft condition.")
            ok = self._add(condition, True)
            self._mandatory()
            self._schedule()
            return ok

    def _reject(self, message):
        self.last_error = message
        self._log("Operation rejected: " + message, "warning")
        return False

    def _set_condition(self, plane, condition):
        if condition not in CONDITIONS:
            return False
        plane["condition"] = condition
        plane["severity"] = CONDITIONS[condition][2]
        plane["color"] = CONDITIONS[condition][3]
        if condition == "Low-Fuel Aircraft":
            plane["fuel"] = min(plane["fuel"], 25)
            if plane["state"] == "waiting":
                self._burn(plane, 0)
        self.decision_version += 1
        if plane["severity"] >= 2:
            plane["emergency_at"] = self.sim_time
            self._log(f"Emergency notification: {plane['id']} — {condition}.", "warning", "emergency")
        self._log(f"Aircraft {plane['id']} condition changed to {condition}.")
        return True

    def modify(self, action, data, replay=False):
        with self.lock:
            if not replay:
                self.tick()
            name = data.get("id")
            plane = self.aircraft.get(name)
            value = data.get("value")
            ok = False
            if action == "condition" and plane and plane["state"] in ("waiting", "parked"):
                ok = self._set_condition(plane, value)
            elif action == "fuel" and plane and plane["state"] in ("waiting", "parked") and isinstance(value, (int, float)) and 0 <= value <= 100:
                plane["fuel"] = float(value)
                if value > 25:
                    plane["warn25"] = False
                if value > 10:
                    plane["warn10"] = False
                if plane["state"] == "waiting":
                    self._burn(plane, 0)
                self._log(f"Aircraft {name} fuel manually set to {value:.1f}%.")
                ok = True
            elif action == "delay" and plane and plane["state"] == "parked" and isinstance(value, (int, float)) and 0 <= value <= 120:
                plane["ready_at"] += value * 60
                plane["ready_logged"] = False
                self._log(f"Aircraft {name} departure delayed by {value:g} simulated minutes.")
                ok = True
            elif action == "turnaround" and plane and plane["state"] == "parked" and isinstance(value, (int, float)) and 0 <= value <= 180:
                plane["ready_at"] = self.sim_time + value * 60
                plane["ready_logged"] = False
                self._log(f"Aircraft {name} remaining turnaround set to {value:g} simulated minutes.")
                ok = True
            elif action == "traffic" and value in (*TRAFFIC_INTERVALS, "Custom"):
                self.traffic = value
                self.next_gen_at = self.sim_time + self.interval()
                self._log(f"Traffic density set to {value}.")
                ok = True
            elif action == "interval" and isinstance(value, (int, float)) and 0.2 <= value <= 300:
                self.custom_interval = value * 100
                self.traffic = "Custom"
                self.next_gen_at = self.sim_time + self.interval()
                self._log(f"Custom traffic interval set to {value:g} real seconds at 100×.")
                ok = True
            elif action == "weather" and value in WEATHER:
                self.weather = value
                self.weather_end = self.sim_time + self.weather_duration if value != "Clear" and not self.keep_weather else None
                self._log(f"Weather changed to {value}.", "warning" if value != "Clear" else "normal")
                ok = True
            elif action == "weather_duration" and isinstance(value, (int, float)) and 1 <= value <= 300:
                self.weather_duration = value * 100
                if self.weather != "Clear" and not self.keep_weather:
                    self.weather_end = self.sim_time + self.weather_duration
                self._log(f"Weather duration set to {value:g} real seconds at 100×.")
                ok = True
            elif action == "keep_weather" and isinstance(value, bool):
                self.keep_weather = value
                self.weather_end = None if value or self.weather == "Clear" else self.sim_time + self.weather_duration
                self._log("Keep Weather Active " + ("ON." if value else "OFF."))
                ok = True
            elif action == "delays" and isinstance(value, bool):
                self.delay_on = value
                self._log("Random departure delays " + ("ON." if value else "OFF."))
                ok = True
            elif action == "emergencies" and isinstance(value, bool):
                self.emergency_on = value
                self._log("Random emergencies " + ("ON." if value else "OFF."))
                ok = True
            elif action == "emergency_probability" and isinstance(value, (int, float)) and 0 <= value <= 100:
                self.emergency_probability = value / 100
                self._log(f"Random emergency probability set to {value:g}%.")
                ok = True
            elif action == "generation" and isinstance(value, bool):
                self.generation_on = value
                self.automation = value
                self.next_gen_at = self.sim_time + self.interval()
                self._log("Automatic traffic " + ("ON." if value else "OFF."))
                ok = True
            elif action == "mode" and value in ("AI", "Python", "Manual ATC"):
                self.mode = value
                self.mode_history.append(value)
                self.ai_future = None
                self.ai_signature = None
                self._log(f"Scheduling mode set to {value}.")
                ok = True
            elif action == "speed" and value in SPEEDS:
                self.speed = value
                self._log(f"Simulation speed set to {value}×.")
                ok = True
            elif action == "day_night" and value in ("Day", "Night"):
                self.day_night = value
                self._log(f"Airport appearance set to {value}.")
                ok = True
            elif action == "seed" and isinstance(value, int) and 0 <= value <= 999999999:
                self.seed = value
                self._log(f"Experiment seed set to {value}.")
                ok = True
            elif action == "experiment_duration" and isinstance(value, (int, float)) and 0 <= value <= 1440:
                self.experiment_duration = value * 60 if value else None
                self.experiment_done = False
                self._log(f"Experiment duration set to {value:g} simulated minutes." if value else "Experiment duration cleared.")
                ok = True
            if not ok:
                return self._reject("Invalid scenario change or aircraft state.")
            self.decision_version += 1
            if not replay and action != "mode":
                self._record_change(action, {"id": name, "value": value})
            if not replay:
                self._mandatory()
                self._schedule()
            return True

    def set_speed(self, speed):
        return self.modify("speed", {"value": speed})

    def set_automation(self, enabled):
        return self.modify("generation", {"value": enabled})

    def set_paused(self, paused):
        with self.lock:
            self.tick()
            self.paused = bool(paused)
            self.last_real = self.clock()
            self._log("Simulation paused." if paused else "Simulation resumed.")
            return True

    def depart_plane(self):
        with self.lock:
            self.tick()
            planes = scheduler.eligible(self)
            if not planes:
                return self._reject("No parked aircraft is ready for departure.")
            return self.manual_action({"action": "DEPART", "id": planes[0]["id"]})

    def _start_divert(self, plane, reason, source):
        self.decision_version += 1
        plane["state"] = "diverting"
        plane["phase"] = 0.0
        plane["wait_at_diversion"] = max(0, self.sim_time - plane["created_at"])
        plane["diversion_start"] = (plane["x"], plane["y"])
        plane["diversion_reason"] = reason
        self._log(f"Aircraft {plane['id']} diverting: {reason}. Fuel {plane['fuel']:.1f}%, {plane['condition']}.", "warning", "diversion")
        self.last_decision = {"action": "DIVERT", "id": plane["id"], "source": source, "time": round(self.sim_time, 2), "reason": reason}

    def _mandatory(self):
        if self.paused:
            return
        if scheduler.free_lanes(self):
            return
        for plane in list(scheduler.waiting(self)):
            if plane["severity"] >= 2 or plane["fuel"] <= 10:
                self._start_divert(plane, "terminal full during emergency", "mandatory rule")
                self._log(f"Mandatory diversion decision recorded for {plane['id']}.", "warning", "emergency")

    def _start(self, choice, source, reason="", congestion=""):
        self.decision_version += 1
        action = choice["action"]
        name = choice.get("id")
        if action == "WAIT" or action == "HOLD":
            self.wait_streak += 1
            self.next_decision_at = self.sim_time + 300
            self._log((f"Aircraft {name} continues holding." if action == "HOLD" else "Airport instructed to wait.") + (" " + reason[:100] if reason else ""))
        elif action == "DIVERT":
            self._start_divert(self.aircraft[name], reason or "operational decision", source)
            self.wait_streak = 0
            self.next_decision_at = self.sim_time
        else:
            plane = self.aircraft[name]
            self.active = name
            plane["phase"] = 0.0
            self.wait_streak = 0
            self.next_decision_at = self.sim_time
            if action == "LAND":
                lane = choice["lane"]
                self.lanes[lane] = name
                plane["lane"] = lane
                plane["state"] = "approach"
                plane["wait_at_approval"] = self.sim_time - plane["created_at"]
                plane["approach_start"] = (plane["x"], plane["y"])
                plane["approach_duration"] = max(PHASE_TIME["approach"], math.dist(plane["approach_start"], (1070, 430)) / 2)
                self._log(f"Lane {lane} reserved for {name}. Aircraft approved for landing.")
            else:
                plane["state"] = "taxi_out"
                self._log(f"Aircraft {name} departing.")
        self.last_decision = {"action": action, "id": name, "source": source, "time": round(self.sim_time, 2), "reason": reason[:120], "congestion": congestion[:80]}
        self._log(f"Decision source: {source} — {action}" + (f" {name}" if name else "") + ".", kind="decision")

    def manual_action(self, choice, after_advice=False):
        with self.lock:
            self.tick()
            if self.mode != "Manual ATC":
                self.metrics["rejected_user"] += 1
                return self._reject("Select Manual ATC mode for direct clearance.")
            if self.paused:
                self.metrics["rejected_user"] += 1
                return self._reject("Resume the simulation before issuing a clearance.")
            if not scheduler.valid_choice(self, choice):
                self.metrics["rejected_user"] += 1
                self.metrics["conflicts"] += 1
                return self._reject("Operation conflicts with aircraft, runway or terminal state.")
            if choice["action"] in ("LAND", "DEPART") and self.active:
                self.metrics["rejected_user"] += 1
                return self._reject("Movement path is occupied.")
            recommended = scheduler.python_choice(self)
            same = all(choice.get(k) == recommended.get(k) for k in ("action", "id", "lane"))
            if not same and choice["action"] in ("LAND", "DEPART", "DIVERT"):
                self.metrics["deviations"] += 1
                self._log("Manual decision differs from recommended order.", "warning", "decision")
            self.metrics["user_decisions"] += 1
            if after_advice:
                self.metrics["advice_accepted"] += 1
            reason = choice.get("reason", "")
            reason = reason[:120] if isinstance(reason, str) else ""
            self._start(choice, "user after AI advice" if after_advice else "user independent", reason)
            self.advice = None
            return True

    def ask_ai(self, name=None):
        with self.lock:
            self.tick()
            if self.mode != "Manual ATC":
                return self._reject("AI advice is available in Manual ATC mode.")
            if not self.ai_enabled:
                return self._reject("AI advice unavailable: " + self.ai_status + ".")
            if self.advice_future and not self.advice_future.done():
                return self._reject("AI advice already requested.")
            opts = scheduler.choices(self)
            if name:
                opts = [o for o in opts if o.get("id") in (name, None)]
            self.advice = {"status": "Thinking"}
            self.advice_signature = tuple((o["action"], o.get("id"), o.get("lane")) for o in opts)
            self.advice_version = self.decision_version
            self.advice_future = self.executor.submit(self.ai_func, self._ai_data(opts))
            self.metrics["ai_requests"] += 1
            self.manual_advice_requests += 1
            self._log("AI advice requested by user.", kind="decision")
            return True

    def _refresh_advice(self):
        if not self.advice_future or not self.advice_future.done():
            return
        try:
            choice, latency = self.advice_future.result()
            self.metrics["ai_latency_total"] += latency
            self.metrics["ai_responses"] += 1
            if self.advice_version != self.decision_version:
                self.advice = {"status": "Outdated"}
            elif scheduler.valid_choice(self, choice) and isinstance(choice.get("reason"), str) and isinstance(choice.get("congestion"), str):
                sig = (choice["action"], choice.get("id"), choice.get("lane"))
                if sig in self.advice_signature:
                    self.advice = {"status": "Ready", "choice": choice, "reason": str(choice.get("reason", ""))[:140], "congestion": str(choice.get("congestion", ""))[:80]}
                else:
                    self.advice = {"status": "Outdated"}
            else:
                self.metrics["invalid_ai"] += 1
                self.advice = {"status": "Invalid recommendation"}
        except ai.AIError as e:
            self.ai_status = e.status
            self.ai_enabled = False
            self.advice = {"status": "Unavailable: " + e.status}
        except Exception:
            self.advice = {"status": "Unavailable: API error"}
        self.advice_future = None

    def accept_advice(self):
        with self.lock:
            self.tick()
            if not self.advice or self.advice.get("status") != "Ready" or self.advice_version != self.decision_version:
                return self._reject("No current AI recommendation to accept.")
            return self.manual_action(self.advice["choice"], True)

    def reject_advice(self):
        with self.lock:
            self.tick()
            if not self.advice or self.advice.get("status") != "Ready":
                return self._reject("No current AI recommendation to reject.")
            self.metrics["advice_rejected"] += 1
            self._log("User rejected AI recommendation.", kind="decision")
            self.advice = None
            return True

    def _finish_phase(self, plane, event_time):
        state = plane["state"]
        self.decision_version += 1
        name = plane["id"]
        lane = plane["lane"]
        if state == "approach":
            plane["state"] = "landing"
        elif state == "landing":
            plane["state"] = "taxi_in"
            self.metrics["landings"] += 1
            self.metrics["wait_total"] += plane["wait_at_approval"]
            self.metrics["wait_max"] = max(self.metrics["wait_max"], plane["wait_at_approval"])
            self.metrics["fuel_landing_total"] += plane["fuel"]
            if plane["emergency_at"] is not None:
                self.metrics["emergency_total"] += event_time - plane["emergency_at"]
                self.metrics["emergency_count"] += 1
                self.metrics["emergency_landings"] += 1
        elif state == "taxi_in":
            plane["state"] = "parked"
            plane["parked_at"] = event_time
            delay = 0
            rng = self._rng("delay:" + str(plane["source_attempt"] if plane["source_attempt"] is not None else name))
            if self.delay_on and rng.random() < 0.15:
                delay = rng.randint(5, 20) * 60
            plane["ready_at"] = event_time + TURNAROUND + delay
            self.active = None
            self._log(f"Aircraft {name} parked at Lane {lane}.")
            if delay:
                self._log(f"Aircraft {name} random departure delay: {delay / 60:.0f} simulated minutes.")
        elif state == "taxi_out":
            plane["state"] = "takeoff"
        elif state == "takeoff":
            self.lanes[lane] = None
            self.active = None
            self.metrics["departures"] += 1
            del self.aircraft[name]
            self._log(f"Aircraft {name} departed. Lane {lane} vacant.")
        plane["phase"] = 0.0
        if state != "takeoff":
            plane["x"], plane["y"], plane["angle"] = position(plane["state"], lane, 0)

    def _move(self, step):
        left = step
        while left > 0 and self.active:
            plane = self.aircraft[self.active]
            state = plane["state"]
            speed, clearance = WEATHER[self.weather]
            factor = speed / (clearance if state in ("landing", "takeoff") else 1)
            duration = plane["approach_duration"] if state == "approach" else PHASE_TIME[state]
            used = min(left, (duration - plane["phase"]) / factor)
            plane["phase"] += used * factor
            left -= used
            if state in ("landing", "takeoff"):
                self.metrics["runway_time"] += used
            if state in ("approach", "landing"):
                self._burn(plane, used)
            if state == "approach":
                plane["x"], plane["y"], plane["angle"] = approach_point(plane["approach_start"], plane["phase"] / duration)
            else:
                plane["x"], plane["y"], plane["angle"] = position(state, plane["lane"], plane["phase"] / duration)
            if plane["phase"] >= duration - 1e-7:
                self._finish_phase(plane, self.sim_time - left)
                if state == "taxi_in":
                    self.metrics["occupancy_time"] += left

    def _burn(self, plane, step):
        plane["fuel"] = max(0.0, plane["fuel"] - step / 60 * FUEL_PER_SIM_MINUTE)
        if plane["fuel"] <= 25 and not plane["warn25"]:
            self.decision_version += 1
            plane["warn25"] = True
            self._log(f"Low-fuel warning: {plane['id']} at {plane['fuel']:.1f}%.", "warning", "emergency")
        if plane["fuel"] <= 10 and not plane["warn10"]:
            self.decision_version += 1
            plane["warn10"] = True
            self._log(f"Critical fuel warning: {plane['id']} at {plane['fuel']:.1f}%.", "warning", "emergency")

    def _move_airborne(self, step):
        for plane in list(self.aircraft.values()):
            if plane["state"] not in ("waiting", "diverting"):
                continue
            used = min(step, 300 - plane["phase"]) if plane["state"] == "diverting" else step
            self._burn(plane, used)
            if plane["fuel"] <= 0:
                self.metrics["failed"] += 1
                if plane["emergency_at"] is not None:
                    self.metrics["emergency_failures"] += 1
                self._log(f"Failed scenario: {plane['id']} ran out of fuel before landing.", "error", "emergency")
                del self.aircraft[plane["id"]]
                continue
            if plane["state"] == "waiting":
                plane["x"], plane["y"], plane["angle"] = holding(plane["slot"], self.sim_time)
            elif plane["state"] == "diverting":
                plane["phase"] += used
                plane["x"], plane["y"], plane["angle"] = diversion(plane["diversion_start"], plane["phase"] / 300)
                if plane["phase"] >= 300:
                    self.metrics["diverted"] += 1
                    if plane["emergency_at"] is not None:
                        self.metrics["emergency_total"] += self.sim_time - plane["emergency_at"]
                        self.metrics["emergency_count"] += 1
                        self.metrics["emergency_diversions"] += 1
                    self._log(f"Aircraft {plane['id']} diverted. Fuel {plane['fuel']:.1f}%, {plane['condition']}; reason: {plane['diversion_reason']}.", "warning", "diversion")
                    del self.aircraft[plane["id"]]

    def _random_emergencies(self):
        due = [e for e in self.random_events if e["time"] <= self.sim_time]
        self.random_events = [e for e in self.random_events if e["time"] > self.sim_time]
        for event in due:
            plane = self.aircraft.get(event["id"])
            if not plane or plane["state"] not in ("waiting", "parked") or plane["random_emergency"]:
                self._log(f"Scheduled random emergency for {event['id']} was not applied; aircraft unavailable.", kind="emergency")
                continue
            rng = self._rng("event:" + str(round(event["time"])))
            plane["random_emergency"] = True
            self._set_condition(plane, event["condition"])
            if event["condition"] == "Low-Fuel Aircraft":
                plane["fuel"] = min(plane["fuel"], rng.randint(10, 25))
                if plane["state"] == "waiting":
                    self._burn(plane, 0)
            self._log(f"Random emergency event affected {plane['id']}.", "warning", "emergency")

    def _forecast(self):
        horizon = 3000
        expected = math.ceil(horizon / self.interval()) if self.generation_on else 0
        ready = sum(a["state"] == "parked" and a["ready_at"] <= self.sim_time + horizon for a in self.aircraft.values())
        current = scheduler.airborne(self)
        move, clearance = WEATHER[self.weather]
        emergencies = sum(a["state"] == "waiting" and (a["severity"] >= 2 or a["fuel"] <= 10) for a in self.aircraft.values())
        pressure = current + expected - ready * move / clearance + emergencies * 0.5 + (0.5 if self.active else 0)
        predicted = min(MAX_AIRBORNE, max(0, math.ceil(pressure)))
        load = pressure / MAX_AIRBORNE
        if load >= 0.9 or not scheduler.free_lanes(self) and current >= 7:
            risk = "Critical"
        elif load >= 0.7 or not scheduler.free_lanes(self):
            risk = "High"
        elif load >= 0.4:
            risk = "Moderate"
        else:
            risk = "Low"
        action = scheduler.python_choice(self)
        label = action["action"] + (" " + action["id"] if action.get("id") else "")
        return {"current_occupancy": current, "predicted_occupancy": predicted, "expected_incoming": expected, "available_lanes": len(scheduler.free_lanes(self)), "risk": risk, "recommended_action": label}

    def _ai_data(self, opts):
        return {"simulated_seconds": round(self.sim_time), "incoming": [{"id": a["id"], "condition": a["condition"], "severity": a["severity"], "fuel": round(a["fuel"], 1), "waiting_seconds": round(self.sim_time - a["created_at"]), "position": {"x": round(a["x"]), "y": round(a["y"])}} for a in scheduler.waiting(self)], "terminals": [{"lane": lane, "aircraft": name, "remaining_seconds": max(0, round(self.aircraft[name]["ready_at"] - self.sim_time)) if name and self.aircraft[name]["state"] == "parked" else None} for lane, name in self.lanes.items()], "weather": self.weather, "runway_available": self.active is None, "congestion": self._forecast(), "eligible_operations": opts}

    def _schedule(self):
        if self.paused or self.mode == "Manual ATC" or self.active or self.sim_time < self.next_decision_at:
            return
        suggested = scheduler.python_choice(self)
        actionable = any(o["action"] in ("LAND", "DEPART") for o in scheduler.choices(self))
        if not actionable and not scheduler.waiting(self):
            return
        if self.mode == "Python" or not self.ai_enabled:
            if self.mode == "AI" and suggested["action"] != "WAIT":
                self.metrics["fallbacks"] += 1
            if suggested["action"] != "WAIT":
                self._start(suggested, "Python fallback" if self.mode == "AI" else "Python automatic")
            return
        opts = scheduler.choices(self)
        sig = (self.decision_version, tuple((o["action"], o.get("id"), o.get("lane")) for o in opts))
        if self.ai_signature != sig or self.ai_future is None:
            self.ai_signature = sig
            self.ai_since = self.clock()
            self.ai_future = self.executor.submit(self.ai_func, self._ai_data(opts))
            self.metrics["ai_requests"] += 1
            self._log("AI scheduling decision requested.", kind="decision")
            return
        if not self.ai_future.done() and self.clock() - self.ai_since < 4.5:
            return
        choice = suggested
        source = "Python fallback"
        reason = ""
        congestion = ""
        if self.ai_future.done():
            try:
                rec, latency = self.ai_future.result()
                self.metrics["ai_latency_total"] += latency
                self.metrics["ai_responses"] += 1
                if scheduler.valid_choice(self, rec) and isinstance(rec.get("reason"), str) and isinstance(rec.get("congestion"), str):
                    choice = rec
                    source = "AI automatic"
                    reason = str(rec.get("reason", ""))[:120]
                    congestion = rec["congestion"][:80]
                    self.ai_status = "Connected"
                else:
                    self.metrics["invalid_ai"] += 1
                    self._log("Invalid or outdated AI decision. Python fallback active.", "warning", "decision")
            except ai.AIError as e:
                self.ai_status = e.status
                self.ai_enabled = False
                self.ai_retry_at = self.clock() + 60 if e.status == "Connection failure" else 0
                self._log("AI: " + e.status + ". Python fallback active.", "warning", "decision")
            except Exception:
                self.ai_status = "API error"
                self.ai_enabled = False
                self._log("AI request failed. Python fallback active.", "warning", "decision")
        else:
            self.ai_status = "Connection failure"
            self.ai_enabled = False
            self.ai_retry_at = self.clock() + 60
            self._log("AI decision timed out. Python fallback active.", "warning", "decision")
        self.ai_future = None
        self.ai_signature = None
        if source == "Python fallback" and choice["action"] != "WAIT":
            self.metrics["fallbacks"] += 1
        if choice["action"] in ("WAIT", "HOLD") and self.wait_streak >= 2 and actionable:
            choice = suggested
            source = "Python fallback"
            self.metrics["fallbacks"] += 1
            reason = "Repeated wait decisions"
        if choice["action"] != "WAIT" or actionable:
            self._start(choice, source, reason, congestion)

    def _apply_replay(self):
        while self.replay_queue and self.replay_queue[0]["time"] <= self.sim_time:
            item = self.replay_queue.pop(0)
            if item["action"] == "add":
                self._add(item["data"].get("condition", "Normal Aircraft"), True, True)
            else:
                self.modify(item["action"], item["data"], True)
            self._log(f"Scenario replay applied: {item['action']}.", kind="scenario")

    def replay(self, data, mode):
        with self.lock:
            if not isinstance(data, dict) or mode not in ("AI", "Python", "Manual ATC"):
                return self._reject("Invalid replay data or mode.")
            changes = data.get("scenario_changes")
            seed = data.get("seed")
            if not isinstance(changes, list) or not isinstance(seed, int) or len(changes) > 500:
                return self._reject("Replay needs an exported scenario and seed.")
            allowed = {"add", "condition", "fuel", "delay", "turnaround", "traffic", "interval", "weather", "weather_duration", "keep_weather", "delays", "emergencies", "emergency_probability", "generation", "speed", "day_night", "experiment_duration", "seed"}
            if any(not isinstance(c, dict) or c.get("action") not in allowed or not isinstance(c.get("time"), (int, float)) or not isinstance(c.get("data"), dict) for c in changes):
                return self._reject("Replay contains an invalid scenario change.")
            self.reset()
            self.seed = seed
            self.mode = mode
            self.mode_history = [mode]
            self.experiment_duration = data.get("experiment_duration") if isinstance(data.get("experiment_duration"), (int, float)) else None
            self.replay_queue = sorted(changes, key=lambda c: c["time"])
            self.scenario_changes = changes.copy()
            self._apply_replay()
            self._log(f"Scenario replay started in {mode} mode.", kind="scenario")
            return True

    def tick(self):
        with self.lock:
            now = self.clock()
            real_dt = max(0, now - self.last_real)
            self.last_real = now
            self.real_elapsed += real_dt
            self._refresh_ai()
            self._refresh_advice()
            if self.paused:
                return
            dt = real_dt * self.speed
            while dt > 0:
                step = min(dt, 20)
                marks = [self.next_gen_at if self.generation_on else None, self.weather_end, self.experiment_duration, self.next_decision_at]
                if self.replay_queue:
                    marks.append(self.replay_queue[0]["time"])
                if self.random_events:
                    marks.append(min(e["time"] for e in self.random_events))
                marks += [a["ready_at"] for a in self.aircraft.values() if a["state"] == "parked"]
                for mark in marks:
                    if mark is not None and mark > self.sim_time + 1e-8:
                        step = min(step, mark - self.sim_time)
                self.metrics["occupancy_time"] += sum(a["state"] == "parked" for a in self.aircraft.values()) * step
                self.sim_time += step
                self._move(step)
                self._move_airborne(step)
                self._apply_replay()
                self._random_emergencies()
                if self.weather_end is not None and self.sim_time >= self.weather_end:
                    self.weather = "Clear"
                    self.weather_end = None
                    self._log("Weather event ended. Clear conditions restored.")
                for plane in self.aircraft.values():
                    if plane["state"] == "parked" and not plane["ready_logged"] and self.sim_time >= plane["ready_at"]:
                        plane["ready_logged"] = True
                        self._log(f"Aircraft {plane['id']} ready for departure.")
                if self.generation_on and self.sim_time >= self.next_gen_at:
                    self.arrival_attempt += 1
                    self._add("Random Aircraft", False, attempt=self.arrival_attempt)
                    self.next_gen_at = self.sim_time + self.interval()
                self._mandatory()
                self._schedule()
                if self.experiment_duration and not self.experiment_done and self.sim_time >= self.experiment_duration:
                    self.experiment_done = True
                    self.paused = True
                    self._log("Experiment duration reached. Simulation paused.", kind="scenario")
                dt -= step
            if real_dt == 0:
                self._mandatory()
                self._schedule()

    def _metrics(self):
        m = self.metrics
        return {
            "total_generated": m["generated"],
            "successful_landings": m["landings"],
            "successful_departures": m["departures"],
            "diverted_aircraft": m["diverted"],
            "rejected_arrivals": m["rejected_arrivals"],
            "average_waiting_seconds": m["wait_total"] / m["landings"] if m["landings"] else 0,
            "maximum_waiting_seconds": m["wait_max"],
            "average_emergency_handling_seconds": m["emergency_total"] / m["emergency_count"] if m["emergency_count"] else 0,
            "emergency_landings": m["emergency_landings"],
            "emergency_diversions": m["emergency_diversions"],
            "emergency_failures": m["emergency_failures"],
            "failed_scenarios": m["failed"],
            "average_fuel_at_landing": m["fuel_landing_total"] / m["landings"] if m["landings"] else 0,
            "runway_utilization": m["runway_time"] / self.sim_time if self.sim_time else 0,
            "terminal_utilization": m["occupancy_time"] / (2 * self.sim_time) if self.sim_time else 0,
            "throughput_per_sim_hour": m["departures"] * 3600 / self.sim_time if self.sim_time else 0,
            "operational_efficiency": m["departures"] / (m["departures"] + m["diverted"] + m["failed"]) if m["departures"] + m["diverted"] + m["failed"] else 0,
            "ai_requests": m["ai_requests"],
            "invalid_ai_decisions": m["invalid_ai"],
            "python_fallback_decisions": m["fallbacks"],
            "average_api_response_seconds": m["ai_latency_total"] / m["ai_responses"] if m["ai_responses"] else 0,
            "user_decisions": m["user_decisions"],
            "rejected_user_decisions": m["rejected_user"],
            "ai_advice_accepted": m["advice_accepted"],
            "ai_advice_rejected": m["advice_rejected"],
            "recommended_order_deviations": m["deviations"],
            "scheduling_conflicts": m["conflicts"],
        }

    def run_record(self):
        return {"seed": self.seed, "mode": self.mode_history[0] if len(set(self.mode_history)) == 1 else "Mixed", "ai_assisted_human": self.manual_advice_requests > 0, "simulated_elapsed_seconds": round(self.sim_time, 2), "real_elapsed_seconds": round(self.real_elapsed, 2), **self._metrics()}

    def export_data(self):
        with self.lock:
            self.tick()
            return {"project": "AeroGuard AI", "seed": self.seed, "mode": self.mode, "experiment_duration": self.experiment_duration, "traffic": self.traffic, "custom_interval_sim_seconds": self.custom_interval, "weather_duration_sim_seconds": self.weather_duration, "random_emergency_probability": self.emergency_probability, "arrival_schedule": self.arrival_schedule.copy(), "scenario_changes": self.scenario_changes.copy(), "events": self.history.copy(), "current_run": self.run_record(), "completed_runs": self.runs.copy()}

    def state(self):
        with self.lock:
            self.tick()
            planes = []
            order = scheduler.waiting(self)
            rank = {a["id"]: i for i, a in enumerate(order)}
            for a in self.aircraft.values():
                item = {k: a[k] for k in ("id", "state", "condition", "severity", "color", "fuel", "lane", "x", "y", "angle")}
                item["waiting_seconds"] = max(0, self.sim_time - a["created_at"]) if a["state"] == "waiting" else a.get("wait_at_approval", 0) if a["state"] in ("approach", "landing") else a.get("wait_at_diversion", 0) if a["state"] == "diverting" else 0
                if a["state"] == "parked":
                    item["remaining"] = max(0, a["ready_at"] - self.sim_time)
                if a["state"] == "waiting":
                    move = WEATHER[self.weather][0]
                    approach = max(PHASE_TIME["approach"], math.dist((a["x"], a["y"]), (1070, 430)) / 2) / move
                    clearance = WEATHER[self.weather][1]
                    op = ((PHASE_TIME["landing"] + PHASE_TIME["takeoff"]) * clearance + PHASE_TIME["taxi_in"] + PHASE_TIME["taxi_out"] + PHASE_TIME["approach"]) / move
                    free = scheduler.free_lanes(self)
                    terminal_wait = 0 if free else min((max(0, p["ready_at"] - self.sim_time) for p in self.aircraft.values() if p["state"] == "parked"), default=TURNAROUND) + op
                    active_wait = op if self.active else 0
                    item["approach_eta_seconds"] = round(approach)
                    item["estimated_landing_wait_seconds"] = round(terminal_wait + active_wait + rank[a["id"]] * op)
                elif a["state"] == "approach":
                    move = WEATHER[self.weather][0]
                    item["approach_eta_seconds"] = round((a["approach_duration"] - a["phase"]) / move)
                    item["estimated_landing_wait_seconds"] = 0
                elif a["state"] == "landing":
                    move, clearance = WEATHER[self.weather]
                    item["approach_eta_seconds"] = round((PHASE_TIME["landing"] - a["phase"]) * clearance / move)
                    item["estimated_landing_wait_seconds"] = 0
                planes.append(item)
            if self.paused:
                signals = {"left": "red", "right": "red"}
            elif self.active:
                phase = self.aircraft[self.active]["state"]
                signals = {"left": "green" if phase == "takeoff" else "red", "right": "green" if phase == "landing" else "red"}
            else:
                choice = scheduler.python_choice(self)
                signals = {"left": "green" if choice["action"] == "DEPART" else "red", "right": "green" if choice["action"] == "LAND" else "red"}
            return {
                "sim_time": self.sim_time, "real_elapsed": self.real_elapsed, "speed": self.speed,
                "automation": self.generation_on, "generation_on": self.generation_on, "mode": self.mode, "paused": self.paused,
                "traffic": self.traffic, "custom_interval_real_100x": self.custom_interval / 100,
                "weather": self.weather, "weather_remaining_real": max(0, (self.weather_end - self.sim_time) / self.speed) if self.weather_end is not None else None,
                "weather_duration_real_100x": self.weather_duration / 100, "keep_weather": self.keep_weather,
                "delay_on": self.delay_on, "emergency_on": self.emergency_on, "emergency_probability": self.emergency_probability * 100,
                "day_night": self.day_night, "seed": self.seed, "experiment_duration_minutes": self.experiment_duration / 60 if self.experiment_duration else 0,
                "ai_status": self.ai_status, "advice": self.advice, "last_decision": self.last_decision,
                "aircraft": planes, "lanes": self.lanes.copy(), "active": self.active,
                "airborne": scheduler.airborne(self), "parked": sum(a["state"] == "parked" for a in self.aircraft.values()), "total": len(self.aircraft),
                "max_total": MAX_TOTAL, "max_airborne": MAX_AIRBORNE, "can_add": scheduler.can_add(self),
                "can_depart": bool(scheduler.eligible(self)) and self.mode == "Manual ATC" and not self.paused,
                "terminal_full": not scheduler.free_lanes(self), "next_arrival": max(0, (self.next_gen_at - self.sim_time) / self.speed) if self.generation_on else None,
                "runway_status": "In use" if self.active else "Available", "signals": signals,
                "priority_queue": [{"id": a["id"], "condition": a["condition"], "fuel": round(a["fuel"], 1), "score": scheduler.score(self, a)} for a in order],
                "permitted_actions": scheduler.choices(self),
                "congestion": self._forecast(), "events": self.events[-80:], "metrics": self._metrics(), "runs": self.runs.copy() + ([self.run_record()] if self.experiment_done else []), "last_error": self.last_error,
            }
