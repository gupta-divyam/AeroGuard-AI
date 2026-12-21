from config import FUEL_PER_SIM_MINUTE, LANES, MAX_AIRBORNE, MAX_TOTAL, PHASE_TIME, WEATHER


def airborne(s):
    return sum(a["state"] in ("waiting", "approach", "landing", "diverting") for a in s.aircraft.values())


def can_add(s):
    return airborne(s) < MAX_AIRBORNE and len(s.aircraft) < MAX_TOTAL


def free_lanes(s):
    return [lane for lane in LANES if s.lanes[lane] is None]


def eligible(s):
    planes = [a for a in s.aircraft.values() if a["state"] == "parked" and s.sim_time >= a["ready_at"]]
    return sorted(planes, key=lambda a: (a["parked_at"], a["created_at"], a["id"]))


def score(s, a):
    wait = max(0, s.sim_time - a["created_at"]) / 60
    weather = 1 / WEATHER[s.weather][0]
    expected = 3000 / s.interval() if s.generation_on else 0
    pressure = min(1.5, (airborne(s) + expected - len(free_lanes(s))) / MAX_AIRBORNE)
    fuel = (100 - a["fuel"]) * (12 if a["fuel"] <= 25 else 4)
    return round(a["severity"] * 1000 + fuel * weather * (1 + max(0, pressure) * 0.25) + wait * 2 + (30 if s.active else 0), 2)


def waiting(s):
    planes = [a for a in s.aircraft.values() if a["state"] == "waiting"]
    return sorted(planes, key=lambda a: (-score(s, a), a["created_at"], -a["x"], a["id"]))


def choices(s):
    opts = []
    if not s.active:
        for a in eligible(s):
            opts.append({"action": "DEPART", "id": a["id"]})
        for a in waiting(s):
            for lane in free_lanes(s):
                opts.append({"action": "LAND", "id": a["id"], "lane": lane})
    for a in waiting(s):
        opts.append({"action": "HOLD", "id": a["id"]})
        opts.append({"action": "DIVERT", "id": a["id"]})
    opts.append({"action": "WAIT"})
    return opts


def python_choice(s):
    if s.active:
        return {"action": "WAIT"}
    incoming = waiting(s)
    lanes = free_lanes(s)
    if incoming and lanes and (incoming[0]["severity"] >= 2 or incoming[0]["fuel"] <= 10):
        return {"action": "LAND", "id": incoming[0]["id"], "lane": lanes[0]}
    departures = eligible(s)
    if incoming and not lanes and not departures and incoming[0]["fuel"] <= 25:
        parked = [a for a in s.aircraft.values() if a["state"] == "parked"]
        soonest = min((max(0, a["ready_at"] - s.sim_time) for a in parked), default=0)
        move, clearance = WEATHER[s.weather]
        path_time = (PHASE_TIME["taxi_out"] + PHASE_TIME["takeoff"] * clearance) / move
        endurance = incoming[0]["fuel"] * 60 / FUEL_PER_SIM_MINUTE
        if endurance < soonest + path_time:
            return {"action": "DIVERT", "id": incoming[0]["id"]}
    if departures:
        return {"action": "DEPART", "id": departures[0]["id"]}
    if incoming and lanes:
        return {"action": "LAND", "id": incoming[0]["id"], "lane": lanes[0]}
    return {"action": "WAIT"}


def valid_choice(s, choice):
    if not isinstance(choice, dict):
        return False
    return any(all(choice.get(k) == v for k, v in opt.items()) for opt in choices(s))
