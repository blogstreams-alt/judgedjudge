# Timestamps

Each `.json` here is a copy of one version file of the judgedjudge.com chain. The `.ots` next to it is an
[OpenTimestamps](https://opentimestamps.org) proof that the file existed by a certain date.

```
pip install opentimestamps-client
ots verify 000030.json.ots
```

- `first/`: the first chain, `chain/` on the site
- `v2/`: the current chain, `chain/v2/` on the site
