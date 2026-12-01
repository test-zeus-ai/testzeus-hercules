# Run your tests on Hearth

> **Watch it:** [Connect Hercules to Hearth](videos.md#17-connect-hercules-to-hearth) (1:10).

[TestZeus Hearth](https://testzeus.com/hearth) is a free, open-source (AGPL-3.0) farm for browsers,
iOS simulators and Android emulators that you run on your own Kubernetes cluster. Hercules has
Hearth built in: once you connect a farm, any passed test can run on it from the tester UI or the
command line, with a live view, take control and a video of every session. Nothing leaves your
network and nothing is billed.

- **Hearth repository:** [github.com/test-zeus-ai/testzeus-hearth](https://github.com/test-zeus-ai/testzeus-hearth)
- **Website:** [testzeus.com/hearth](https://testzeus.com/hearth)
- **Hearth guides:** [Getting started](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/getting-started.md),
  [Install](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/install.md),
  [Teams and keys](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/teams-and-keys.md),
  [Playwright](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/playwright.md),
  [Devices](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/devices.md),
  [Pools and scaling](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/pools-and-scaling.md),
  [Hosts](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/hosts.md) and
  [Troubleshooting](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/troubleshooting.md)
- **Issues and questions about the farm:** [Hearth issues](https://github.com/test-zeus-ai/testzeus-hearth/issues)

This page is the short path from a fresh Hercules to a test running on Hearth. The details shared
with the other clouds (the egress policy, exported projects, CI) are in
[Running tests on clouds](clouds.md).

## What runs where

| You run | Where it runs |
|---|---|
| `hercules run` and the tester UI | On this machine, in a local browser. The model reads the steps and decides what to do. |
| A passed run, sent to Hearth | The exported test runs on a browser of your farm (Chromium, Firefox or WebKit, on Linux). Hercules follows it and shows the result and a link to the farm's session page. |
| A native app test, sent to Hearth | On your farm's iOS simulators and Android emulators, through the farm's Appium hub. |

Hearth runs the exported test, not the model, so a cloud run needs no model and no Hercules on the farm.

## 1. Start a farm

You need Docker and [kind](https://kind.sigs.k8s.io/) for a local farm. For a real cluster, follow the
[Hearth install guide](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/install.md).

```bash
curl -fsSL https://raw.githubusercontent.com/test-zeus-ai/testzeus-hearth/main/install.sh | sh
hearth up local    # a local farm on kind at http://localhost:8080; prints your key
```

`hearth up local` prints your team's key. `hearth key` prints it again, or read the
`hearth-key-<team>` secret in the farm's namespace.

## 2. Install the runner tools

Hercules runs the exported test with pytest and pytest-playwright (and the Appium Python client for
apps). Add them once:

```bash
pip install 'testzeus-hercules[cloud]'
```

## 3. Connect Hercules to the farm

Pick one of these.

**In the tester UI.** Run `hercules serve`, open **Integrations** and find the Hearth card (it is
first, tagged *Recommended*). Enter the farm's address and the key, and click **Connect**.
Hercules saves them and checks them with the farm straight away. Use **Test connection** to check
again and **Fetch devices** to list the farm's browser and device pools.

**From the command line.**

```bash
echo "$HEARTH_KEY" | hercules cloud connect hearth --url http://localhost:8080
hercules cloud check hearth
hercules cloud devices hearth
```

**With environment variables**, where Hercules runs (for example in CI):

| Variable | Meaning |
|---|---|
| `HEARTH_URL` | The farm's address, for example `https://hearth.example.com` or `http://localhost:8080` |
| `HEARTH_KEY` | Your team's key |
| `HEARTH_POOL` | Optional: a pool to use instead of the farm's default for the browser or device |

Hercules saves the key in `~/.hercules/clouds.env`, readable only by you, and never writes it into
a file it exports.

A farm on `localhost`, or on a host you list in `egress.local_hosts`, also works when the egress
policy is `local`, because nothing leaves your network. Any other address needs `hybrid-text` or
`hybrid` ([Modes and privacy](modes-and-privacy.md)).

## 4. Run a test on Hearth

1. Run a case until it passes: `hercules run .hercules/cases/<case>.json`, or **Run** in the tester UI.
2. Send it to the farm.
   - **UI:** open the run, click **Run on a cloud**, keep **Hearth**, choose a browser (default: the run's own) and click **Run on Hearth**.
   - **CLI:** `hercules cloud run <run-id> --cloud hearth`, with `--browser firefox` or `--browser webkit` to choose another engine (a run that ran in Chromium is refused on Firefox, so keep the run's own browser, or run the case in that browser first).
3. Follow it. The run page shows the status and, when the run is done, **Open session**: the farm's
   session page (`<farm>/sessions/<id>`) with the live view, take control and the video. Each session is named after
   the case, so you can find it in the farm's UI.

Hercules checks that the farm runs the same Playwright version as this Hercules: the farm refuses a
client whose Playwright `major.minor` differs from the pool's. `hercules cloud check hearth` warns
when no pool matches. Fix it by adding a pool for that version
(`kubectl -n hearth get browserpools` lists them; see
[Pools and scaling](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/pools-and-scaling.md)).

## Native apps

Set `"cloud": "hearth"` in a case's `mobile` section, or send a passed native run with
`--cloud hearth`. Hercules uploads the app to the farm (an `.apk`, a `.zip`, or an iOS simulator
build as `.app.zip`), refers to it as `hearth:app:<sha256>` and uses the farm's Appium hub.
Real-device builds (`.ipa`, `.aab`) need a real device cloud. A device pool must have a device
ready; `hercules cloud devices hearth` shows how many are. See [Mobile testing](mobile-testing.md)
and Hearth's [Devices](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/devices.md) and
[Hosts](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/hosts.md) guides.

## Run the same test from your CI

Download the test as a ready-to-run project and run it in your pipeline:

```bash
hercules cloud bundle <run-id> --cloud hearth --out my-test.zip
unzip my-test.zip && pip install -r requirements.txt
HEARTH_URL=https://hearth.example.com HEARTH_KEY=... pytest tests
```

The project has `tests/test_<case>.py`, `conftest.py`, `requirements.txt` and a `README.md`. Keep
`HEARTH_KEY` in your CI's secret store.

## The video: connect Hercules to Hearth

[![Connect Hercules to Hearth (1:10)](../assets/videos/features/17-connect-to-hearth.jpg)](../assets/videos/features/17-connect-to-hearth.mp4)

[Connect Hercules to Hearth](videos.md#17-connect-hercules-to-hearth) (1:10) does this from the terminal on a
local farm: `hercules cloud connect`, `hercules cloud check`, a run, `hercules cloud run` with the
session link, and `hercules cloud bundle`. The other [feature videos](videos.md) cover the rest of Hercules.

## Troubleshooting

| You see | Do this |
|---|---|
| "Hearth refused the key" | Check the key and that the address is the farm it belongs to; `hercules cloud check hearth` says which. |
| "this farm runs Playwright 1.64 for chromium, not 1.65" | Add a pool for your Playwright version to the farm, or install the farm's Playwright version for the exported test. |
| "does not look like a Hearth farm", or the farm can't be reached | Use the address of the farm's gateway (for a local farm, `http://localhost:8080`) and check that the farm is up. Under the `local` egress policy only `localhost` and `egress.local_hosts` are allowed. |
| An app run waits and never starts | The device pool has no ready device. `hercules cloud devices hearth` shows the ready count; add a host (Hearth's [Hosts](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/hosts.md) guide). |
| Edge is refused | Hearth's browsers are Chromium, Firefox and WebKit, on Linux. |

More: [Hearth's troubleshooting guide](https://github.com/test-zeus-ai/testzeus-hearth/blob/main/docs/guide/troubleshooting.md)
and [Troubleshooting](troubleshooting.md).
