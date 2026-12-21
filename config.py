HOST = "127.0.0.1"
PORT = 8080
TURNAROUND = 3000
WEATHER_DURATION = 5000
SPEEDS = (100, 200, 500)
MAX_AIRBORNE = 10
MAX_TOTAL = 12
LANES = (1, 2)
PHASE_TIME = {"approach": 180, "landing": 240, "taxi_in": 360, "taxi_out": 360, "takeoff": 240}
TRAFFIC_INTERVALS = {"Low": 3000, "Medium": 1000, "High": 500, "Extreme": 200}
WEATHER = {"Clear": (1.0, 1.0), "Rain": (0.8, 1.25), "Fog": (0.6, 1.5), "Storm": (0.4, 2.0)}
CONDITIONS = {
    "Normal Aircraft": (50, 100, 0, "#dfe9e4"),
    "Low-Fuel Aircraft": (10, 25, 1, "#e1bf72"),
    "Medical Emergency": (40, 100, 3, "#ed8e81"),
    "Technical Malfunction": (30, 100, 2, "#bb9be2"),
    "Critical Emergency": (5, 15, 4, "#e76f6f"),
}
FUEL_PER_SIM_MINUTE = 0.2
