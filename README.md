# AeroGuard AI

A local airport operations simulator built for my independent research project on AI-assisted air traffic management.

## Project scope

The simulator is designed to compare AI scheduling, rule-based Python scheduling and manual ATC decisions. It includes aircraft emergencies, fuel management, holding patterns, diversions, weather, traffic density, departure delays, congestion prediction, performance statistics and day/night controls. The design supports up to 12 active aircraft with two parking positions and one runway operation at a time.

## Main features

- AI, Python and manual ATC scheduling modes
- AI recommendations for human controllers
- Normal, low-fuel and emergency aircraft
- Dynamic priority queues, holding patterns and estimated arrival times
- Aircraft diversion and random emergency events
- Adjustable traffic density, weather and weather duration
- Random departure delays and congestion prediction
- Manual aircraft controls and adjustable simulation speed
- Performance statistics and day/night mode
- Runway safety constraints and aircraft capacity limits

## Setup

Once the simulator source is uploaded, install the dependencies and run:

```bash
pip install -r requirements.txt
python3 main.py
```

For AI mode, create a local `api_key.txt` containing your own OpenAI API key. Never commit this file.

## Development and research

I developed AeroGuard AI to support my independent research project. I designed the concept, defined the simulation rules and worked on the Python backend. My own work focused on aircraft movement, scheduling logic, runway restrictions, fuel management, emergency handling and the integration of AI-assisted decisions.

I used OpenAI Codex to help build the dashboard and automated testing system. AI tools also assisted with development and debugging. I personally went through the entire codebase to understand how the components work together and check for possible errors, including the AI-assisted portions. This review does not mean that the software is guaranteed to be error-free.

The purpose of the simulator is to compare AI-based, rule-based and human-controlled scheduling under controlled experimental conditions. It is a research platform, not a real-world air traffic control system.

## Status

Repository setup is in progress. Source code and experimental results will be added separately.

Author: Divyam Gupta
