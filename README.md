# c9-riftledger
League of Legends macro scouting and Fearless draft analysis. An independent entry prepared for the Cloud9 x JetBrains Sky's The Limit Hackathon 2026.

## Run locally
Requires Python 3.14 or newer. From this repository's root:
1. Eligible judges and participants should obtain their own official dataset via https://cloud9.devpost.com/resources. Put the official starter folder beside this repository, or set STL_DATA_DIR to the local path of your authorized copy.
2. Run python -B -m riftledger check-compliance.
3. Run python -B -m riftledger serve --port 8766.
4. Open http://127.0.0.1:8766 and select a locally available series.

Do not expose the local workbench to the public internet. No GRID or tournament data, caches, exports or credentials are bundled. The MIT license covers the original project code only, not the separate official dataset. Use the dataset only on the terms provided by its licensor. Analysis and draft estimates are exploratory aids, not causal claims or calibrated forecasts.