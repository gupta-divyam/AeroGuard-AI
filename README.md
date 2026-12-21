# AeroGuard AI

A local airport operations simulator built for my independent research project on AI-assisted air traffic management.

## Project scope

The simulator is designed to compare AI scheduling, rule-based Python scheduling and manual ATC decisions. It includes aircraft emergencies, fuel management, holding patterns, diversions, weather, traffic density, departure delays, congestion prediction, performance statistics and day/night controls. The design supports up to 12 active aircraft with two parking positions and one runway operation at a time.

## Setup

Once the simulator source is uploaded, install the dependencies and run:

```bash
pip install -r requirements.txt
python3 main.py
```

For AI mode, create a local `api_key.txt` containing your own OpenAI API key. Never commit this file.

## Development and research

I developed the project concept, defined the simulation rules and directed development. OpenAI Codex was used to assist with implementation, debugging and testing. The simulator is intended as a research platform, not a real-world air traffic control system.

## Status

Repository setup is in progress. Source code and experimental results will be added separately.

Author: Divyam Gupta
