# AeroGuard AI experiment notes

This is a simplified software experiment. Its values do not represent aviation operating standards.

## Fixed layout and limits

The model has one runway, one curved taxiway and two parking lanes. At most one landing, taxi or departure movement uses that shared path. Up to 10 aircraft may be airborne and 12 may be active in total. Two aircraft may be parked. An approved aircraft follows an animated approach from holding to the runway entrance before landing. Diverting aircraft remain active until their exit animation ends.

## Timing and conditions

The simulation clock advances by real elapsed seconds multiplied by 100, 200 or 500. Standard parking turnaround is 3,000 simulated seconds (50 simulated minutes). Fuel falls by 0.2 percentage points per simulated minute while airborne. This is an experimental assumption. Warnings occur at 25% and 10%; an aircraft reaching 0% while waiting or diverting produces a failed scenario.

| Traffic | Interval in simulated seconds | 100× real seconds | 200× real seconds | 500× real seconds |
|---|---:|---:|---:|---:|
| Low | 3000 | 30 | 15 | 6 |
| Medium | 1000 | 10 | 5 | 2 |
| High | 500 | 5 | 2.5 | 1 |
| Extreme | 200 | 2 | 1 | 0.4 |

A custom interval is entered as real seconds at 100× and converted to simulated seconds. Rejected attempts are counted; missed attempts do not become an arrival backlog.

| Weather | Movement speed | Runway time factor |
|---|---:|---:|
| Clear | 100% | 1× |
| Rain | 80% | 1.25× |
| Fog | 60% | 1.5× |
| Storm | 40% | 2× |

Weather events last 5,000 simulated seconds by default: 50, 25 or 10 real seconds at the three speeds. A new weather selection restarts the timer. Keep Weather Active prevents automatic restoration. Weather changes movement, ETA estimates, priority scoring and congestion forecasting.

When enabled, a random departure delay has a 15% chance at each parking event and adds 5–20 simulated minutes. When enabled, each automatically admitted aircraft has a 5% chance of a scheduled random emergency 100–900 simulated seconds later. The event applies to that aircraft if it is still present and eligible. Manual changes and random outcomes are logged.

## Scheduling

Python scores waiting aircraft using severity, fuel, waiting time and weather. It gives emergency landings priority when a lane is open; otherwise eligible departures precede normal arrivals. An emergency waiting with both lanes occupied is diverted by a mandatory rule in every mode. Python may also divert a low-fuel aircraft when its estimated fuel endurance is shorter than the time until a lane can open. Unready parked aircraft never depart. AI receives the permitted operations and airport state, chooses an operation, and is checked by the same Python rules. Repeated AI HOLD or WAIT decisions lead to Python fallback in AI mode. Manual ATC permits a valid departure, landing, hold, diversion or wait outside the recommended order and records that deviation.

The congestion forecast uses a 50 simulated minute horizon. It combines current airborne count, expected arrival attempts, ready terminal aircraft, weather-adjusted movement capacity, emergency pressure and runway occupancy. The four risk levels are Low, Moderate, High and Critical. It is a simple numerical estimate, not a calibrated prediction.

## Reproducible comparison

Set a seed and experiment duration before a run. Automatic arrival condition and starting fuel are generated from the seed and external attempt number. Random event timing is also seeded. Export JSON to preserve the seed, arrival attempts, event log and timestamped manual scenario changes. Replay it in AI, Python or Manual ATC mode. Modes can admit different aircraft when capacity differs, so compare the actual event logs as well as summary values.

A Manual ATC run with an AI advice request is labelled as human scheduling with AI assistance. This uses the same scheduling engine as Manual ATC. The Research page compares only runs that have been completed by the duration limit or archived by reset.

## Recorded measures

CSV and JSON contain counts of generated aircraft, landings, departures, diversions, rejected arrivals, emergency landings, emergency diversions, emergency failures, failed scenarios, AI requests, invalid AI decisions, Python fallback decisions, user decisions and rejected user decisions. Average and maximum waiting time use aircraft that successfully land, measured from creation to landing approval. Emergency handling time covers emergency aircraft that land or complete diversion, measured from emergency onset to that outcome, in simulated seconds. API latency is measured in real seconds. Runway and terminal utilisation divide occupied simulated time by available simulated time. Throughput is successful departures per simulated hour. Operational efficiency is the successful departure count divided by successful departures plus diversions plus failed scenarios. This completion ratio is only a descriptive measure for this simplified model.

No results or performance claims are recorded in advance. The original hand-drawn image and research paper remain to be added.
