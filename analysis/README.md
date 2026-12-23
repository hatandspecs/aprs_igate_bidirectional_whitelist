# Analysis

Scripts that studied KD3CCO-10's own traffic: which digipeaters repeat it,
how far it hears, how busy the channel is, and why W3YA-1 drops long frames.
None of them is needed to build or run a gateway. Several produced the
figures and numbers in articles on the
[hamradio blog](https://hatandspecs.github.io/hamradio/).

## Running them

Run from the repository root, for example
`python3 analysis/channel_load.py LOGDIR OUTDIR`. Each script's docstring
gives its arguments.

- **Python packages** are in `environment-analysis.yml` (pandas, statsmodels,
  folium and the rest):
  `conda env create -f analysis/environment-analysis.yml`.
- **The data is not in this repository.** The scripts read Dire Wolf's console
  logs and dated packet logs from a gateway, passed in as paths. Those logs
  carry other stations' positions and, through SMS gateways, phone numbers,
  so they are kept out of git.
- **aprs.fi lookups** need an API key in `analysis/aprsfi.secrets`, copied
  from `aprsfi.secrets.example`. That file is gitignored.
- **Tests:** `python3 analysis/test_beacon_repeat_rate.py` and
  `python3 analysis/test_heard_spatial.py`.

## Scripts that transmit

`linktest_sweep.py`, `w3ya_length_sweep.py`, `w3ya_matrix.py` and
`w3ya_baud_sweep.sh` send test frames on the air. Use your own callsign and
SSIDs, and run them only as the control operator. `ftx1_test.conf` and
`ftx1_asound.conf` are the Dire Wolf and ALSA settings for the bench radio
they used. The others only read logs.

## Index

| Script | What it does |
|---|---|
| **Shared** | |
| `digi_relay_audit.py` | Parses Dire Wolf logs into frame records; most reports below build on it |
| `aprsis_listen.py` | A read-only APRS-IS listener that logs every packet from one source, through any gateway |
| **Who repeats this station, and who hears it** | |
| `beacon_repeat_rate.py` | How often a digipeater repeats this station's own beacon |
| `heard_spatial.py` | Where this station copies other stations directly, as a map of cells |
| `heard_both_ways.py` | Who this station hears, and who hears it: four maps from one log |
| `message_site_map.py` | Maps of the 2026-11-21 SMS gateway test sites |
| **Frame length at a digipeater** | |
| `digi_length_profile.py` | Which frame lengths a digipeater actually repeats |
| `digi_emission_ceiling.py` | The longest frame a digipeater emits, and whether longer ones existed |
| `linktest_sweep.py`, `linktest_report.py` | Finds the length at which a digipeater stops repeating this station, and rescores a run from the log |
| **W3YA-1** | |
| `w3ya_length_report.py` | Frame length at W3YA-1 over the whole archive |
| `w3ya_length_sweep.py` | A frame-length sweep against one digipeater, everything else held fixed |
| `w3ya_matrix.py` | A two-transmitter, many-length matrix against W3YA-1 |
| `w3ya_baud_sweep.sh`, `w3ya_baud_report.py` | Whether W3YA-1's length edge moves with this station's bit rate |
| `w3ya_modem_population.py` | Which transmitters' long frames W3YA-1 relays |
| `w3ya_variables.py` | What besides length predicts a relay |
| `w3ya_models.py` | Seven models of whether W3YA-1 relays a frame |
| `w3ya_robustness.py` | Robustness checks on that population analysis |
| `w3ya_arm2.py` | Archive tests of the hypotheses that need no transmissions |
| `w3ya_kpc_health.py` | What W3YA-1's own transmissions say about its TNC |
| **Channel load** | |
| `channel_load.py` | Airtime per frame and channel load from the console logs |
| `channel_load_decode.py` | Whether this station decodes fewer digipeater beacons on a busier channel |
| `channel_load_report.py` | Every number, table and figure for the channel-load article |
| `channel_load_map.py` | Map of the digipeaters near the iGate |
| **Digipeaters that came back, and the Santa trackers** | |
| `returning_digis.py`, `returning_digis_maps.py` | Four digipeaters that left in November and returned on 2026-12-17 |
| `santa_maps.py`, `santa_stops.py` | Every Santa tracker copy this station decoded, and their parked stops |
